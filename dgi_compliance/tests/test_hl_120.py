"""Integration tests HL v1.2.0 - manual cancellation of a normalization, e-MCF and MCF, relaunch on the other channel.

Run on a TEST site:
    bench --site <site> set-config allow_tests true
    bench --site <site> run-tests --module dgi_compliance.tests.test_hl_120

Point de vente Kintambo of the HL2 fixtures: e-MCF (simulator) and MCF (protocol simulator behind a real gateway
executor). No real fiscal invoice is emitted.

  C01  e-MCF request created, never confirmed (worker stopped): CANCEL accepted, attempt Cancelled, all journals
  C02  same attempt younger than 2 minutes: refused (the normalization may still be running)
  C03  relaunch on the MCF from the cancelled attempt: forced channel, links both ways, normalized by the MCF
  C04  e-MCF confirmation without answer, not processed by the e-MCF: CANCEL accepted, relaunch possible
  C05  e-MCF confirmation without answer, processed by the e-MCF: CANCEL refused, attempt stays Uncertain
  C06  MCF attempt still queued: withdrawn at once, relaunch on the e-MCF
  C07  MCF attempt taken by the station, normalized before the cancellation: stays normalized, recorded too late
  C08  MCF attempt uncertain (lease expired): cancellation requested, C1h reconciliation, Cancelled, no retry
  C09  rights and refusals: reason required, normalized invoice, relaunch reserved, relaunch only once
  C10  journal of events: the cancellation record names the invoice and the attempt
"""
from unittest import mock

import frappe
from frappe.utils import add_to_date, now_datetime

from dgi_compliance.fiscal import cancellation as C
from dgi_compliance.fiscal import journal as J
from dgi_compliance.fiscal import operations as ops
from dgi_compliance.fiscal import router as R
from dgi_compliance.tests.test_hl2_mcf import GW_K, NID_K, PVF_K
from dgi_compliance.tests.test_routage_dgi import CASHIER, RoutageBase, count

OP = "DGI Fiscal Operation"
REASON = "Essai d'annulation HL v1.2.0"


class TestManualCancellation(RoutageBase):
    def mcf_first(self):
        frappe.db.set_value("DGI Point of Sale", PVF_K, {"primary_channel": "MCF", "priority_reason": "Tests annulation",
                                                        "active_channel": "MCF"})
        frappe.clear_document_cache("DGI Point of Sale", PVF_K)
        frappe.db.set_value("DGI Gateway", GW_K, "last_seen", now_datetime())
        frappe.db.commit()

    def stuck_emcf_request(self, age_s=300):
        """e-MCF request created on the simulator, never confirmed: the worker stopped after the creation."""
        from dgi_compliance.edef import client
        from dgi_compliance.edef.mapper import build_invoice_request
        si = self.invoice(pvf=PVF_K)
        route = R.route(si)
        self.assertEqual(route.channel, "e-MCF")
        op_name = J.start_emcf(si, route)
        frappe.local.dgi_emcf_token = route.emcf_token
        try:
            created = client.create_invoice(build_invoice_request(si))
        finally:
            frappe.local.dgi_emcf_token = None
        uid = created["data"]["uid"]
        frappe.db.set_value("Sales Invoice", si.name, "custom_dgi_uid", uid, update_modified=False)
        frappe.db.set_value(OP, op_name, {"emcf_uid": uid, "queued_at": add_to_date(now_datetime(), seconds=-age_s)})
        frappe.db.commit()
        return self.reload(si), frappe.get_doc(OP, op_name), uid

    # ---------- C01 ----------
    def test_C01_emcf_request_never_confirmed_is_cancelled(self):
        si, op, uid = self.stuck_emcf_request()
        self.assertIn(uid, self.emcf.pending)
        res = C.cancel_normalization(si.name, REASON)
        self.assertEqual((res["stage"], res["channel"], res["relaunch_on"]), ("cancelled", "e-MCF", "MCF"))
        self.assertNotIn(uid, self.emcf.pending)                         # CANCEL received by the e-MCF
        op.reload()
        self.assertEqual((op.status, op.error_code, op.cancel_requested_by), ("Cancelled", C.CODE, "Administrator"))
        self.assertIn("acceptee", op.cancel_proof)
        si = self.reload(si)
        self.assertEqual((si.custom_dgi_status, si.custom_dgi_uid), ("Pending", None))
        self.assertTrue(frappe.db.exists("DGI Exchange Log", {"reference_invoice": si.name, "direction": "cancel-manual"}))
        self.assertTrue(frappe.db.exists("DGI Gateway Event", {"event_code": C.EVENT, "sales_invoice": si.name,
                                                               "fiscal_operation": op.name}))
        info = C.cancellation_info(si.name)
        self.assertIsNone(info["cancel"])
        self.assertEqual((info["relaunch"]["operation"], info["relaunch"]["target"]), (op.name, "MCF"))

    # ---------- C02 ----------
    def test_C02_recent_emcf_request_may_still_be_running(self):
        si, op, uid = self.stuck_emcf_request(age_s=10)
        with self.assertRaises(frappe.ValidationError) as ctx:
            C.cancel_normalization(si.name, REASON)
        self.assertIn("peut-etre encore en cours", str(ctx.exception))
        self.assertIn(uid, self.emcf.pending)
        self.assertEqual(frappe.db.get_value(OP, op.name, "status"), "Pending")

    # ---------- C03 ----------
    def test_C03_relaunch_on_the_mcf_from_the_cancelled_attempt(self):
        si, op, _uid = self.stuck_emcf_request()
        C.cancel_normalization(si.name, REASON)
        before = count("RENVOI_MANUEL")
        res = C.relaunch_on_channel(op.name)
        self.assertEqual(res["stage"], "queued-mcf")
        new = self.op_of(si)
        self.assertEqual((new.channel, new.status, new.previous_operation), ("MCF", "Queued", op.name))
        self.assertIn(R.RENVOI_MANUEL, new.routing_rule)
        self.assertEqual(frappe.db.get_value(OP, op.name, "relaunched_operation"), new.name)
        self.assertEqual(count("RENVOI_MANUEL"), before + 1)
        _msg, _res, answer = self.kintambo.cycle()
        self.assertEqual(answer["status"], "Normalized")
        si = self.reload(si)
        self.assertEqual((si.custom_dgi_status, si.custom_dgi_channel), ("Normalized", "MCF"))

    # ---------- C04 ----------
    def test_C04_unanswered_confirmation_not_processed_is_cancelled(self):
        for _i in range(3):
            self.emcf.inject("PUT", "/api/invoice", "timeout")
        with mock.patch("dgi_compliance.edef.client.time.sleep"):
            si = self.invoice(pvf=PVF_K)
            self.request(si)
        op = self.op_of(si)
        self.assertEqual(op.status, "Uncertain")
        res = C.cancel_normalization(si.name, REASON)
        self.assertEqual(res["stage"], "cancelled")
        self.assertEqual(frappe.db.get_value(OP, op.name, ["status", "error_code"]), ("Cancelled", C.CODE))
        self.assertEqual(C.cancellation_info(si.name)["relaunch"]["target"], "MCF")

    # ---------- C05 ----------
    def test_C05_unanswered_confirmation_registered_by_the_emcf_stays_uncertain(self):
        for _i in range(3):
            self.emcf.inject("PUT", "/api/invoice", "timeout")
        with mock.patch("dgi_compliance.edef.client.time.sleep"):
            si = self.invoice(pvf=PVF_K)
            self.request(si)
        op = self.op_of(si)
        uid = self.reload(si).custom_dgi_uid
        totals = self.emcf.pending[uid]["totals"]
        self.emcf._confirm(uid, {"total": totals["total"], "vtotal": totals["vtotal"]})   # it reached the e-MCF
        before = count("ANNULATION_REFUSEE")
        res = C.cancel_normalization(si.name, REASON)
        self.assertEqual((res["ok"], res["stage"]), (False, "uncertain"))
        self.assertIn("portail", res["message"])
        self.assertEqual(frappe.db.get_value(OP, op.name, "status"), "Uncertain")
        self.assertEqual(self.reload(si).custom_dgi_uid, uid)
        self.assertEqual(count("ANNULATION_REFUSEE"), before + 1)
        self.assertIsNone(C.cancellation_info(si.name)["relaunch"])

    # ---------- C06 ----------
    def test_C06_queued_mcf_attempt_is_withdrawn_then_relaunched_on_the_emcf(self):
        self.mcf_first()
        si = self.invoice(pvf=PVF_K)
        self.assertEqual(self.request(si)["stage"], "queued-mcf")
        op = self.op_of(si)
        res = C.cancel_normalization(si.name, REASON)
        self.assertEqual((res["stage"], res["channel"]), ("cancelled", "MCF"))
        self.assertIn("retiree de la file", frappe.db.get_value(OP, op.name, "cancel_proof"))
        self.assertTrue(self.kintambo.lease().get("idle"))               # the station never gets it
        res = C.relaunch_on_channel(op.name)
        self.assertTrue(res.get("ok"), res)
        si = self.reload(si)
        self.assertEqual((si.custom_dgi_status, si.custom_dgi_channel), ("Normalized", "e-MCF"))
        new = frappe.get_doc(OP, si.custom_dgi_operation)
        self.assertEqual((new.channel, new.previous_operation), ("e-MCF", op.name))
        self.assertEqual(frappe.db.get_value(OP, op.name, "relaunched_operation"), new.name)

    # ---------- C07 ----------
    def test_C07_normalized_by_the_mcf_before_the_cancellation_stays_normalized(self):
        self.mcf_first()
        si = self.invoice(pvf=PVF_K)
        self.request(si)
        msg = self.kintambo.lease()
        self.assertEqual(msg.get("fn"), si.name)
        res = C.cancel_normalization(si.name, REASON)
        self.assertEqual(res["stage"], "cancel-requested")
        op = self.op_of(si)
        self.assertEqual((op.status, op.cancel_requested), ("Leased", 1))
        before = count("ANNULATION_IMPOSSIBLE")
        answer = self.kintambo.send(self.kintambo.executor.execute(msg))
        self.assertEqual(answer["status"], "Normalized")
        self.assertEqual(self.reload(si).custom_dgi_status, "Normalized")
        self.assertEqual(count("ANNULATION_IMPOSSIBLE"), before + 1)

    # ---------- C08 ----------
    def test_C08_uncertain_mcf_attempt_reconciled_then_cancelled_without_retry(self):
        self.mcf_first()
        si = self.invoice(pvf=PVF_K)
        self.request(si)
        self.assertEqual(self.kintambo.lease().get("fn"), si.name)       # taken, never executed (station stopped)
        op = self.op_of(si)
        self.expire(op.name)
        ops.expire_leases(NID_K)
        self.assertEqual(frappe.db.get_value(OP, op.name, "status"), "Uncertain")
        res = C.cancel_normalization(si.name, REASON)
        self.assertEqual(res["stage"], "cancel-requested")
        self.assertEqual(C.cancellation_info(si.name)["cancel"]["requested"], 1)
        msg, _res, answer = self.kintambo.cycle()
        self.assertEqual(msg["op_type"], "CHECK")
        self.assertEqual(answer["status"], "Cancelled")
        op.reload()
        self.assertEqual((op.status, op.error_code), ("Cancelled", C.CODE))
        self.assertIn("C1h", op.cancel_proof)
        self.assertEqual(frappe.db.count(OP, {"sales_invoice": si.name, "status": "Queued"}), 0)   # no automatic retry
        self.assertEqual(self.reload(si).custom_dgi_status, "Pending")
        self.assertTrue(C.relaunch_on_channel(op.name).get("ok"))
        self.assertEqual(self.reload(si).custom_dgi_channel, "e-MCF")

    # ---------- C09 ----------
    def test_C09_rights_and_refusals(self):
        si, op, _uid = self.stuck_emcf_request()
        with self.assertRaises(frappe.ValidationError):
            C.cancel_normalization(si.name, " ")
        C.cancel_normalization(si.name, REASON)
        frappe.set_user(CASHIER)
        try:
            with self.assertRaises(frappe.PermissionError):
                C.relaunch_on_channel(op.name)
            self.assertFalse(C.cancellation_info(si.name)["relaunch"]["allowed"])
        finally:
            frappe.set_user("Administrator")
        with self.assertRaises(frappe.ValidationError):
            C.relaunch_on_channel(op.name, "e-MCF")                       # same channel: use Normaliser
        C.relaunch_on_channel(op.name)
        with self.assertRaises(frappe.ValidationError):
            C.relaunch_on_channel(op.name)                                # only once
        self.kintambo.cycle()
        with self.assertRaises(frappe.ValidationError) as ctx:
            C.cancel_normalization(si.name, REASON)
        self.assertIn("facture d'avoir", str(ctx.exception))

    # ---------- C10 ----------
    def test_C10_rejected_attempt_still_goes_to_the_other_channel(self):
        self.mcf_first()
        si = self.invoice(pvf=PVF_K)
        self.request(si)
        op = self.op_of(si)
        frappe.db.set_value(OP, op.name, {"status": "Rejected", "error_code": "TEST"})
        frappe.db.commit()
        from dgi_compliance.fiscal.registry import reroute_rejected
        self.assertTrue(reroute_rejected(op.name).get("ok"))
        si = self.reload(si)
        self.assertEqual(si.custom_dgi_channel, "e-MCF")
        self.assertEqual(frappe.db.get_value(OP, op.name, "relaunched_operation"), si.custom_dgi_operation)

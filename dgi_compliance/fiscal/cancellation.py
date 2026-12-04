"""Manual cancellation of a normalization in progress, on either channel, and relaunch on the other channel.

Both DGI protocols define the cancellation of a normalization in progress:
  * e-MCF (API v1.3, section 1.3): PUT /api/invoice/{uid}/CANCEL on a request not yet finalized;
  * MCF (protocole SFE-MCF v1.0, command 38h): data "C" cancels the invoice opened on the MCF ("E:ANNULEE").
A normalized invoice is never cancelled: it is credited (FA / EA, nature RAN).

The cancellation is recorded three times: on the attempt (DGI Fiscal Operation: status Cancelled, code
ANNULATION_MANUELLE, who, when, why and the proof), in the journal of events (DGI Gateway Event
ANNULATION_NORMALISATION, linked to the invoice and to the attempt) and, on the e-MCF, in the exchange journal
(direction cancel-manual). From that record a DGI Fiscal Manager relaunches the invoice on the other channel
(rule RENVOI_MANUEL): the new attempt points to the cancelled one, the cancelled one to the new one.

The proof that the invoice was not normalized is the only condition to relaunch elsewhere:
  e-MCF - the e-MCF accepted the CANCEL; or the SFE never sent the CONFIRM (none in the exchange journal):
          the request then expires by itself after 2 minutes. A CONFIRM sent without answer and a CANCEL refused
          prove nothing: the attempt stays Uncertain (check the DGI portal, then "Liberer la confirmation
          incertaine").
  MCF   - Queued (never given to the station): withdrawn at once under row lock.
          Leased, Uncertain, Checking: the cancellation is REQUESTED. The station reconciles through C1h and
          cancels the invoice left open on the MCF (38h "C"). Proven not normalized: Cancelled. Normalized on the
          MCF before the cancellation: the invoice is normalized, the request is recorded as too late.
"""
import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime, time_diff_in_seconds

from dgi_compliance.fiscal.router import CHANNEL_EMCF, CHANNEL_MCF, CHANNELS, FISCAL_ROLES, other_channel

DOCTYPE = "DGI Fiscal Operation"
CODE = "ANNULATION_MANUELLE"
EVENT = "ANNULATION_NORMALISATION"
CANCELLABLE = ("Pending", "Queued", "Leased", "Uncertain", "Checking")
EMCF_GRACE_S = 120          # an e-MCF request expires after 2 minutes (API e-MCF v1.3): younger, it may be running
MIN_REASON = 5


# --------------------------------------------------------------------------- helpers
def _log_event(code, message, *, level="Alerte", op=None, invoice=None, details=None):
    from dgi_compliance.gateway.events import log_event
    return log_event(op.get("gateway") if op else None, code, message, level=level, details=details,
                     point_of_sale=op.get("point_of_sale") if op else None,
                     device=op.get("mcf_device") if op else None,
                     invoice=invoice or (op.get("sales_invoice") if op else None),
                     operation=op.name if op else None)


def _can_cancel(invoice) -> bool:
    return bool(frappe.has_permission("Sales Invoice", "write", invoice)
                or set(frappe.get_roles()) & set(FISCAL_ROLES))


def _is_fiscal_manager() -> bool:
    return bool(set(frappe.get_roles()) & set(FISCAL_ROLES))


def current_operation(invoice: str):
    """Attempt in progress of the invoice, or None."""
    rows = frappe.get_all(DOCTYPE, filters={"sales_invoice": invoice, "status": ["in", list(CANCELLABLE)]},
                          pluck="name", order_by="creation desc", limit=1)
    return frappe.get_doc(DOCTYPE, rows[0]) if rows else None


def relaunchable_operation(invoice: str):
    """Last attempt of the invoice cancelled by hand and not relaunched yet."""
    rows = frappe.get_all(DOCTYPE, filters={"sales_invoice": invoice, "status": "Cancelled", "error_code": CODE,
                                            "relaunched_operation": ["is", "not set"]},
                          pluck="name", order_by="creation desc", limit=1)
    return frappe.get_doc(DOCTYPE, rows[0]) if rows else None


def _pvf_token(pvf):
    if not pvf or not frappe.db.exists("DGI Point of Sale", pvf):
        return None
    try:
        return frappe.get_doc("DGI Point of Sale", pvf).get_password("token", raise_exception=False) or None
    except Exception:
        return None


def _invoice_after_cancel(invoice, channel, reason, *, clear_uid=False):
    values = {"custom_dgi_status": "Pending",
              "custom_dgi_error": _("Normalisation annulee ({0}) par {1} : {2}").format(
                  channel, frappe.session.user, reason)[:140]}
    if clear_uid:
        values["custom_dgi_uid"] = None
    frappe.db.set_value("Sales Invoice", invoice, values, update_modified=False)


def _close(op, *, proof, reason, by=None, at=None, result=None):
    """Attempt -> Cancelled, code ANNULATION_MANUELLE (the record a relaunch starts from)."""
    from dgi_compliance.fiscal.operations import _publish
    values = {"status": "Cancelled", "finished_at": now_datetime(), "error_code": CODE,
              "error_message": _("Annulee par {0} : {1}").format(by or frappe.session.user, reason)[:500],
              "cancel_requested": 1, "cancel_requested_by": by or frappe.session.user,
              "cancel_requested_at": at or now_datetime(), "cancel_reason": reason[:1000],
              "cancel_proof": (proof or "")[:1000]}
    if result:
        values["result"] = result
    op.db_set(values)
    _publish(op)


# --------------------------------------------------------------------------- desk
@frappe.whitelist()
def cancellation_info(invoice: str) -> dict:
    """What the 'DGI' menu of the invoice may offer: cancel the attempt in progress, relaunch on the other channel."""
    if not frappe.has_permission("Sales Invoice", "read", invoice):
        frappe.throw(_("Permission insuffisante."), frappe.PermissionError)
    doc = frappe.get_doc("Sales Invoice", invoice)
    out = {"cancel": None, "relaunch": None}
    if doc.docstatus != 0 or doc.get("custom_dgi_status") == "Normalized":
        return out
    op = current_operation(invoice)
    if op:
        out["cancel"] = {"operation": op.name, "channel": op.channel or CHANNEL_MCF, "status": op.status,
                         "requested": cint(op.get("cancel_requested")), "allowed": _can_cancel(invoice)}
    elif doc.get("custom_dgi_uid") and doc.get("custom_dgi_channel") != CHANNEL_MCF:
        out["cancel"] = {"operation": None, "channel": CHANNEL_EMCF, "status": "Pending", "requested": 0,
                         "allowed": _can_cancel(invoice)}
    last = None if op else relaunchable_operation(invoice)
    if last:
        out["relaunch"] = {"operation": last.name, "channel": last.channel or CHANNEL_MCF,
                           "target": other_channel(last.channel or CHANNEL_MCF), "allowed": _is_fiscal_manager()}
    return out


@frappe.whitelist(methods=["POST"])
def cancel_normalization(invoice: str, reason: str) -> dict:
    """'Annuler la normalisation en cours' (Sales Invoice, DGI Fiscal Operation)."""
    reason = (reason or "").strip()
    if len(reason) < MIN_REASON:
        frappe.throw(_("Indiquez le motif de l'annulation."))
    if not _can_cancel(invoice):
        frappe.throw(_("Permission insuffisante sur cette facture."), frappe.PermissionError)
    frappe.db.sql("select name from `tabSales Invoice` where name=%s for update", invoice)
    doc = frappe.get_doc("Sales Invoice", invoice)
    if doc.get("custom_dgi_status") == "Normalized":
        frappe.throw(_("La facture {0} est normalisee (Code DEF/DGI {1}) : une normalisation ne s'annule pas, elle "
                       "se corrige par une facture d'avoir (FA ou EA, nature RAN).").format(
            doc.name, doc.get("custom_dgi_code_def") or "-"), title=_("Annulation impossible"))
    if doc.docstatus != 0:
        frappe.throw(_("Seule une facture en brouillon a une normalisation en cours."))
    if frappe.db.exists(DOCTYPE, {"sales_invoice": invoice, "status": "Dispute"}):
        frappe.throw(_("La facture a une operation en litige : un DGI Fiscal Manager la tranche d'abord (portail DGI)."))
    op = current_operation(invoice)
    if op and (op.channel or CHANNEL_MCF) == CHANNEL_MCF:
        res = _cancel_mcf(doc, op, reason)
    elif op or doc.get("custom_dgi_uid"):
        res = _cancel_emcf(doc, op, reason)
    else:
        frappe.throw(_("Aucune normalisation en cours pour la facture {0}.").format(invoice))
    frappe.db.commit()
    return res


# --------------------------------------------------------------------------- e-MCF
def _cancel_emcf(doc, op, reason):
    from dgi_compliance.edef import client
    from dgi_compliance.edef.audit import log_exchange
    from dgi_compliance.edef.errors import describe
    from dgi_compliance.edef.tasks import _confirm_was_sent
    uid = (op.get("emcf_uid") if op else None) or doc.get("custom_dgi_uid")
    if op and op.status == "Pending" and op.get("queued_at"):
        age = time_diff_in_seconds(now_datetime(), get_datetime(op.queued_at))
        if age < EMCF_GRACE_S and not _confirm_was_sent(doc, uid or "-"):
            frappe.throw(_("La demande e-MCF a ete creee il y a {0} s : la normalisation est peut-etre encore en cours. "
                           "Reessayez dans {1} s (sans confirmation, l'e-MCF l'abandonne de lui-meme apres 2 minutes).")
                         .format(int(age), int(EMCF_GRACE_S - age) + 1), title=_("Normalisation e-MCF en cours"))
    response = None
    if not uid:
        proof = _("aucune demande n'a ete creee sur l'e-MCF")
    else:
        frappe.local.dgi_emcf_token = _pvf_token((op.get("point_of_sale") if op else None)
                                                 or doc.get("dgi_point_of_sale"))
        try:
            response = client.cancel_invoice(uid)
        finally:
            frappe.local.dgi_emcf_token = None
        data = response.get("data") if isinstance(response.get("data"), dict) else {}
        log_exchange("cancel-manual", {"uid": uid, "operation": op.name if op else None, "reason": reason,
                                       "by": frappe.session.user}, response.get("data"), response.get("error"),
                     status_code=response.get("status"), reference_invoice=doc.name)
        if response.get("ok") and not data.get("errorCode"):
            proof = _("e-MCF : annulation acceptee (CANCEL) de la demande {0}").format(uid)
        else:
            answer = describe(data, response.get("error") or _("HTTP {0}").format(response.get("status")))
            if frappe.db.get_value("Sales Invoice", doc.name, "custom_dgi_status") == "Normalized":
                return {"ok": False, "stage": "normalized",
                        "message": _("La facture vient d'etre normalisee : rien a annuler.")}
            if _confirm_was_sent(doc, uid):
                msg = _("L'e-MCF refuse l'annulation de la demande {0} ({1}) alors que sa confirmation a ete envoyee : "
                        "la facture a peut-etre ete enregistree. Verifiez sur le portail de verification DGI, puis "
                        "utilisez 'Liberer la confirmation incertaine' si elle n'y figure pas.").format(uid, answer)
                _log_event("ANNULATION_REFUSEE", _("Facture {0} : {1}").format(doc.name, msg), op=op, invoice=doc.name,
                           details={"uid": uid, "reason": reason, "by": frappe.session.user, "answer": answer})
                return {"ok": False, "stage": "uncertain", "message": msg}
            proof = _("demande {0} jamais confirmee par le SFE (aucune confirmation au journal des echanges) : elle "
                      "expire d'elle-meme ; reponse de l'e-MCF a l'annulation : {1}").format(uid, answer)
    if op:
        _close(op, proof=proof, reason=reason)
    _invoice_after_cancel(doc.name, CHANNEL_EMCF, reason, clear_uid=True)
    _log_event(EVENT, _("Facture {0} : normalisation e-MCF annulee par {1} ({2}). Preuve : {3}.").format(
        doc.name, frappe.session.user, reason, proof), op=op, invoice=doc.name,
        details={"channel": CHANNEL_EMCF, "uid": uid, "reason": reason, "by": frappe.session.user, "proof": proof,
                 "relaunch_on": CHANNEL_MCF})
    return {"ok": True, "stage": "cancelled", "channel": CHANNEL_EMCF, "operation": op.name if op else None,
            "proof": proof, "relaunch_on": other_channel(CHANNEL_EMCF)}


# --------------------------------------------------------------------------- MCF
def _cancel_mcf(doc, op, reason):
    from dgi_compliance.fiscal.operations import expire_leases, locked_status, wake_station, withdraw_queued
    if op.status == "Queued":
        proof = _("retiree de la file avant toute transmission au MCF")
        withdrawn = withdraw_queued(op.name, _("Annulee par {0} : {1}").format(frappe.session.user, reason))
        if withdrawn:
            _close(withdrawn, proof=proof, reason=reason)
            _invoice_after_cancel(doc.name, CHANNEL_MCF, reason)
            _log_event(EVENT, _("Facture {0} : normalisation MCF annulee par {1} ({2}). Preuve : {3}.").format(
                doc.name, frappe.session.user, reason, proof), op=withdrawn, invoice=doc.name,
                details={"channel": CHANNEL_MCF, "reason": reason, "by": frappe.session.user, "proof": proof,
                         "relaunch_on": CHANNEL_EMCF})
            return {"ok": True, "stage": "cancelled", "channel": CHANNEL_MCF, "operation": withdrawn.name,
                    "proof": proof, "relaunch_on": CHANNEL_EMCF}
        locked_status(op.name)                  # taken by the station meanwhile: request the cancellation
        op.reload()
    if cint(op.get("cancel_requested")):
        return {"ok": True, "stage": "cancel-requested", "channel": CHANNEL_MCF, "operation": op.name,
                "message": _("Annulation deja demandee le {0} par {1} : en attente du poste MCF.").format(
                    op.get("cancel_requested_at"), op.get("cancel_requested_by"))}
    op.db_set({"cancel_requested": 1, "cancel_requested_by": frappe.session.user,
               "cancel_requested_at": now_datetime(), "cancel_reason": reason[:1000]})
    if op.status == "Leased" and op.get("lease_expires_at") and get_datetime(op.lease_expires_at) < now_datetime():
        expire_leases(op.mcf_device)
    wake_station(op.mcf_device)
    frappe.db.set_value("Sales Invoice", doc.name, "custom_dgi_error",
                        _("Annulation demandee au MCF par {0} : en attente du poste").format(frappe.session.user)[:140],
                        update_modified=False)
    _log_event("ANNULATION_DEMANDEE", _("Facture {0} : annulation de la normalisation MCF demandee par {1} ({2}) ; "
                                        "operation {3} a l'etat {4}.").format(
        doc.name, frappe.session.user, reason, op.name, op.status), op=op, invoice=doc.name,
        details={"channel": CHANNEL_MCF, "status": op.status, "reason": reason, "by": frappe.session.user})
    return {"ok": True, "stage": "cancel-requested", "channel": CHANNEL_MCF, "operation": op.name,
            "message": _("Le poste MCF traite ou rapproche cette facture : il verifie l'etat du MCF (C1h) et annule la "
                         "facture restee ouverte (38h C). Le resultat met a jour la facture ; si elle a ete normalisee "
                         "entre-temps, elle le reste.")}


def on_mcf_result(op, outcome, *, proven=False, stored=None, message=None) -> bool:
    """Called by fiscal.operations.apply_result for an attempt whose cancellation was requested.
    Returns True when the cancellation is settled here (no automatic retry)."""
    if not cint(op.get("cancel_requested")):
        return False
    reason = op.get("cancel_reason") or _("annulation manuelle")
    if outcome == "normalized":
        _log_event("ANNULATION_IMPOSSIBLE", _("Facture {0} : normalisee par le MCF avant l'annulation demandee par {1}. "
                                              "Elle reste normalisee ; une correction passe par une facture d'avoir.")
                   .format(op.sales_invoice, op.get("cancel_requested_by")), op=op,
                   details={"reason": reason, "requested_by": op.get("cancel_requested_by")})
        return True
    if outcome == "rejected" and proven:
        proof = _("MCF : rapprochement C1h, facture non normalisee ; facture ouverte annulee sur le MCF (38h C) "
                  "s'il y en avait une ({0})").format(message or "-")
        _close(op, proof=proof, reason=reason, by=op.get("cancel_requested_by"), at=op.get("cancel_requested_at"),
               result=stored)
        if op.sales_invoice:
            frappe.db.set_value("Sales Invoice", op.sales_invoice, {
                "custom_dgi_status": "Pending",
                "custom_dgi_error": _("Normalisation annulee (MCF) par {0} : {1}").format(
                    op.get("cancel_requested_by"), reason)[:140]}, update_modified=False)
        _log_event(EVENT, _("Facture {0} : normalisation MCF annulee (demandee par {1} : {2}). Preuve : {3}.").format(
            op.sales_invoice, op.get("cancel_requested_by"), reason, proof), op=op,
            details={"channel": CHANNEL_MCF, "reason": reason, "by": op.get("cancel_requested_by"), "proof": proof,
                     "relaunch_on": CHANNEL_EMCF})
        return True
    return False


# --------------------------------------------------------------------------- relaunch
@frappe.whitelist(methods=["POST"])
def relaunch_on_channel(operation: str, channel: str | None = None) -> dict:
    """A DGI Fiscal Manager sends the invoice of an attempt cancelled by hand, or refused, to the other channel.

    The cancellation or the refusal proves that the invoice was not normalized on the first channel. The invoice
    must still be a draft without any attempt in progress. The channel is imposed (rule RENVOI_MANUEL): the
    other channel must be equipped for the point de vente."""
    from dgi_compliance.edef.tasks import normalize_invoice
    frappe.only_for(FISCAL_ROLES)
    op = frappe.get_doc(DOCTYPE, operation)
    manual = op.status == "Cancelled" and op.get("error_code") == CODE
    if not (manual or op.status == "Rejected"):
        frappe.throw(_("Seule une operation annulee a la main ou refusee peut etre relancee sur l'autre canal."))
    if op.get("relaunched_operation"):
        frappe.throw(_("Cette operation a deja ete relancee : operation {0}.").format(op.relaunched_operation))
    if not op.sales_invoice:
        frappe.throw(_("L'operation n'est plus rattachee a une facture."))
    doc = frappe.get_doc("Sales Invoice", op.sales_invoice)
    if doc.docstatus != 0 or doc.get("custom_dgi_status") == "Normalized":
        frappe.throw(_("La facture {0} n'est plus un brouillon a normaliser.").format(doc.name))
    if current_operation(doc.name) or frappe.db.exists(DOCTYPE, {"sales_invoice": doc.name, "status": "Dispute"}):
        frappe.throw(_("La facture {0} a deja une operation en cours.").format(doc.name))
    source = op.channel or CHANNEL_MCF
    target = channel or other_channel(source)
    if target not in CHANNELS or target == source:
        frappe.throw(_("Canal de relance invalide : choisissez l'autre canal que {0}. Sur le meme canal, utilisez "
                       "'Normaliser (DGI)'.").format(source))
    frappe.flags.dgi_force_channel = target
    try:
        res = normalize_invoice(doc)
    finally:
        frappe.flags.dgi_force_channel = None
    new = frappe.db.get_value("Sales Invoice", doc.name, "custom_dgi_operation")
    if new and new != op.name:
        frappe.db.set_value(DOCTYPE, op.name, "relaunched_operation", new, update_modified=False)
    why = _("annulee a la main") if manual else _("refusee")
    _log_event("RENVOI_MANUEL", _("{0} {1} sur {2} : facture {3} relancee sur {4} par {5} (operation {6}).").format(
        op.name, why, source, doc.name, target, frappe.session.user, new or "-"), op=op, invoice=doc.name,
        details={"from": source, "to": target, "cancelled_operation": op.name, "new_operation": new,
                 "result": res if isinstance(res, dict) else None})
    frappe.db.commit()
    return res or {"ok": True}

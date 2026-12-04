"""Integration tests HL v1.1.0 - tax categories, matrix H, export invoice, controls on the tax templates.

Run on a TEST site (data is committed by the normalization flow):
    bench --site <site> set-config allow_tests true
    bench --site <site> run-tests --module dgi_compliance.tests.test_hl_110

  H01  matrix H installed inactive; once active: group E refused on FV, group B refused on EV, group H warned on EV
  H02  export invoice: BIE / SER lines take the group E template, TAX lines unchanged, VAT 0, stable on a new save
  H03  export invoice without any template mapped to E: refused with the way out
  H04  "Groupe DGI" computed on each line
  H05  item template dropped by ERPNext (tax category, net price bounds): refused, reason named
  H06  invoice without any tax: refused by default; sent in the default group when the settings say so
  H07  group D for a client other than AO: warning by default, refused when the settings say so
  H08  group N without group M: warning
  H09  matrix D = DGI table "Types d'article" (a TAX item in group B is refused at save)
  H10  client data frozen at normalization: a duplicate prints what the original printed
  H11  dgi_invoice_context through the API: read permission on the invoice required
  H12  cleanup of the tax categories: preview, apply, rows of the other categories removed, categories disabled
  H13  custom fields of the first versions: data copied to the current field, field removed, column kept
  H14  templates per group: plan, creation, mapping, nothing replaced on a second run
  H15  Seller NIF different from the company NIF: warning
  H16  update patch: idempotent, matrix H inactive, journalized
"""
import json

import frappe
from frappe.utils import flt

from dgi_compliance.tests import fixtures as fx
from dgi_compliance.tests.test_hl1_emcf import HL1Base, reload

MATRIX_H = "H - Invoice Type / Tax Group"


def _messages():
    return " ".join(str(m) for m in (frappe.message_log or []))


class TestHL110(HL1Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from dgi_compliance.patches.hl1_1.mise_a_niveau import execute
        execute()
        frappe.db.commit()

    def setUp(self):
        super().setUp()
        frappe.message_log = []

    def tearDown(self):
        frappe.db.rollback()
        for field, value in (("no_tax_invoice_action", "Bloquer"), ("group_d_non_ao_action", "Avertir"),
                             ("default_nif", "A0700190Q")):
            frappe.db.set_single_value("DGI Compliance Settings", field, value)
        frappe.db.set_value("DGI Validation Matrix", {"matrix_type": MATRIX_H}, "is_active", 0)
        frappe.db.commit()
        frappe.clear_cache(doctype="DGI Compliance Settings")
        frappe.set_user("Administrator")

    def _setting(self, field, value):
        frappe.db.set_single_value("DGI Compliance Settings", field, value)
        frappe.clear_cache(doctype="DGI Compliance Settings")

    def _matrix_h(self, active):
        frappe.db.set_value("DGI Validation Matrix", {"matrix_type": MATRIX_H}, "is_active", active)
        frappe.flags.pop("_dgi_matrix_cache", None)

    def _invoice(self, customer, lines, template="DGI TVA HT", save=True, **extra):
        """Invoice whose lines carry exactly the given item tax template (None = like ERPNext found none)."""
        si = frappe.new_doc("Sales Invoice")
        si.company, si.posting_date, si.due_date, si.currency = fx.COMPANY, frappe.utils.nowdate(), \
            frappe.utils.nowdate(), "CDF"
        si.customer = frappe.db.get_value("Customer", {"customer_name": customer}) or customer
        si.selling_price_list = "Standard Selling"
        for code, qty, price, itt in lines:
            si.append("items", {"item_code": code, "qty": qty, "rate": price, "price_list_rate": price,
                                "income_account": fx.acc("Sales"), "cost_center": fx.acc("Main"),
                                "item_tax_template": itt})
        if template:
            si.taxes_and_charges = fx._stt(template)
            for t in frappe.get_doc("Sales Taxes and Charges Template", si.taxes_and_charges).taxes:
                si.append("taxes", {k: t.get(k) for k in ("charge_type", "account_head", "rate", "description",
                                                           "included_in_print_rate", "cost_center")})
        si.update(extra)
        if save:
            si.insert(ignore_permissions=True)
        return si

    def _item(self, code, itype="BIE", taxes=None):
        if not frappe.db.exists("Item", code):
            frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": "Products",
                            "stock_uom": "Nos", "is_stock_item": 0, "dgi_item_type": itype}).insert(ignore_permissions=True)
        item = frappe.get_doc("Item", code)
        item.set("taxes", taxes or [])
        item.save(ignore_permissions=True)
        return code

    def _category(self, name):
        if not frappe.db.exists("Tax Category", name):
            frappe.get_doc({"doctype": "Tax Category", "title": name}).insert(ignore_permissions=True)
        frappe.db.set_value("Tax Category", name, "disabled", 0)
        return name

    # ---------- H01 ----------
    def test_H01_matrix_h(self):
        rows = frappe.get_all("DGI Validation Matrix", filters={"matrix_type": MATRIX_H},
                              fields=["invoice_type", "tax_group", "status", "enforcement", "is_active"])
        self.assertEqual(len(rows), 3 + 3 + 3 * 5 + 3 * 13)
        self.assertFalse(any(r.is_active for r in rows))
        e_template = fx._itt("DGI E Export")
        # inactive: group E on a FV passes the matrices
        self._invoice("CLIENT PM SARL", [("DGI-E-CAFE", 1, 10000, e_template)])
        self._matrix_h(1)
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._invoice("CLIENT PM SARL", [("DGI-E-CAFE", 1, 10000, e_template)])
        self.assertIn("Matrice H", str(ctx.exception))
        self.assertIn("reserve aux factures EV", str(ctx.exception))
        from dgi_compliance.edef.matrix import collect_violations
        si = self._invoice("CLIENT PM SARL", [("DGI-B-LAIT", 1, 10000, fx._itt("DGI B 16"))], save=False,
                           dgi_invoice_type="EV")
        si.custom_dgi_export = 0           # the switch to E is not applied: only the matrix is checked
        v = [x for x in collect_violations(si) if x["matrix"].startswith("Matrice H")]
        self.assertEqual([x["enforcement"] for x in v], ["Block"])
        si = self._invoice("CLIENT PM SARL", [("DGI-B-LAIT", 1, 10000, fx._itt("DGI B 16"))], save=False,
                           dgi_invoice_type="EV")
        frappe.db.set_value("DGI Validation Matrix", {"matrix_type": MATRIX_H, "invoice_type": "EV",
                                                      "tax_group": "B"}, "enforcement", "Warn")
        frappe.flags.pop("_dgi_matrix_cache", None)
        try:
            v = [x for x in collect_violations(si) if x["matrix"].startswith("Matrice H")]
            self.assertEqual([x["enforcement"] for x in v], ["Warn"])
        finally:
            frappe.db.set_value("DGI Validation Matrix", {"matrix_type": MATRIX_H, "invoice_type": "EV",
                                                          "tax_group": "B"}, "enforcement", "Block")
            frappe.db.commit()

    # ---------- H02 ----------
    def test_H02_export_invoice_takes_group_e(self):
        si = fx.make_invoice("CLIENT PM SARL", [("DGI-B-LAIT", 2, 10000), ("DGI-B-SERV", 1, 5000),
                                                ("DGI-L-ACCISE", 1, 1000)],
                             custom_dgi_export=1, dgi_invoice_type="EV")
        si = reload(si)
        e_template = fx._itt("DGI E Export")
        self.assertEqual([it.item_tax_template for it in si.items],
                         [e_template, e_template, fx._itt("DGI L Prelevement")])
        self.assertEqual([it.dgi_line_tax_group for it in si.items], ["E", "E", "L"])
        self.assertEqual(flt(si.total_taxes_and_charges), 0)
        self.assertEqual(flt(si.grand_total), 26000)
        # a new save: ERPNext puts the item's template back, the SFE sets E again
        si.save(ignore_permissions=True)
        si = reload(si)
        self.assertEqual(si.items[0].item_tax_template, e_template)
        self.assertEqual(flt(si.grand_total), 26000)
        self.assertEqual(flt(si.payment_schedule[0].payment_amount) if si.payment_schedule else 26000, 26000)
        si.submit()
        si = self.assertNormalized(si)
        self.assertEqual([i["taxGroup"] for i in self.request_of(si)["items"]], ["E", "E", "L"])

    # ---------- H03 ----------
    def test_H03_export_without_group_e_template(self):
        settings = frappe.get_single("DGI Compliance Settings")
        settings.set("tax_group_map", [r for r in settings.tax_group_map if r.edef_tax_group != "E"])
        settings.flags.ignore_mandatory = True
        settings.save(ignore_permissions=True)
        try:
            with self.assertRaises(frappe.ValidationError) as ctx:
                fx.make_invoice("CLIENT PM SARL", [("DGI-B-LAIT", 1, 10000)], custom_dgi_export=1,
                                dgi_invoice_type="EV")
            self.assertIn("groupe E", str(ctx.exception))
        finally:
            fx._settings()
            frappe.db.commit()

    # ---------- H04 ----------
    def test_H04_dgi_group_on_each_line(self):
        si = fx.make_invoice("CLIENT PM SARL", [("DGI-B-LAIT", 1, 10000), ("DGI-C-FARINE", 1, 45000),
                                                ("DGI-A-HC", 1, 5000)])
        self.assertEqual([it.dgi_line_tax_group for it in reload(si).items], ["B", "C", "S"])
        meta = frappe.get_meta("Sales Invoice Item")
        self.assertTrue(meta.get_field("dgi_line_tax_group").read_only)
        self.assertTrue(meta.get_field("item_tax_template").in_list_view)

    # ---------- H05 ----------
    def test_H05_template_dropped_by_erpnext(self):
        loc = self._category("LOC-TEST")
        b16 = fx._itt("DGI B 16")
        code = self._item("DGI-T-CATEGORIE", taxes=[{"item_tax_template": b16, "tax_category": loc}])
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._invoice("CLIENT PM SARL", [(code, 1, 10000, None)])
        msg = str(ctx.exception)
        self.assertIn("LOC-TEST", msg)
        self.assertIn(code, msg)
        # net price bounds: ERPNext fills a missing template at save without the price (bounds ignored), the
        # silent drop happens when the price is entered on the form: checked on the line as the form sends it
        from dgi_compliance.edef.tax_lines import evaluate_item_tax_templates
        code = self._item("DGI-T-BORNES", taxes=[{"item_tax_template": b16, "minimum_net_rate": 0,
                                                  "maximum_net_rate": 24}])
        si = self._invoice("CLIENT PM SARL", [(code, 1, 10000, None)], save=False)
        si.items[0].base_net_rate = 10000
        v = evaluate_item_tax_templates(si)
        self.assertEqual(len(v), 1)
        self.assertIn("prix nets de 0.0 a 24.0", v[0]["message"])
        si.items[0].base_net_rate = 20
        self.assertEqual(evaluate_item_tax_templates(si), [])

    # ---------- H06 ----------
    def test_H06_invoice_without_any_tax(self):
        code = self._item("DGI-T-SANS-TAXE")
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._invoice("CLIENT PM SARL", [(code, 1, 10000, None)], template=None)
        self.assertIn("Facture sans aucune taxe", str(ctx.exception))
        self._setting("no_tax_invoice_action", "Groupe par defaut")
        si = self._invoice("CLIENT PM SARL", [(code, 1, 10000, None)], template=None)
        self.assertEqual(reload(si).items[0].dgi_line_tax_group, "A")

    # ---------- H07 ----------
    def test_H07_group_d_outside_ao(self):
        d = fx._itt("DGI D Derogatoire")
        self._invoice("CLIENT PM SARL", [("DGI-D-EQUIP", 1, 10000, d)], dgi_comment_a="EXO-123")
        self.assertIn("groupe D", _messages())
        self._setting("group_d_non_ao_action", "Bloquer")
        with self.assertRaises(frappe.ValidationError):
            self._invoice("CLIENT PM SARL", [("DGI-D-EQUIP", 1, 10000, d)], dgi_comment_a="EXO-123")
        frappe.message_log = []
        self._invoice("Ambassade de Test", [("DGI-D-EQUIP", 1, 10000, d)], dgi_comment_a="EXO-123")
        self.assertNotIn("groupe D", _messages())

    # ---------- H08 ----------
    def test_H08_group_n_without_m(self):
        from dgi_compliance.edef.matrix import collect_violations
        si = fx.make_invoice("CLIENT PM SARL", [("DGI-N-TVA-ESS", 1, 300)], save=False)
        v = [x for x in collect_violations(si) if x["matrix"] == "Groupe N"]
        self.assertEqual([x["enforcement"] for x in v], ["Warn"])
        si = fx.make_invoice("CLIENT PM SARL", [("DGI-M-ESSENCE", 1, 2000), ("DGI-N-TVA-ESS", 1, 300)], save=False)
        self.assertFalse([x for x in collect_violations(si) if x["matrix"] == "Groupe N"])

    # ---------- H09 ----------
    def test_H09_matrix_d_dgi_table(self):
        rows = frappe.get_all("DGI Validation Matrix", filters={"matrix_type": "D - Item Type / Tax Group",
                                                                "is_active": 1},
                              fields=["item_type", "tax_group", "status"])
        self.assertIn(frappe._dict(item_type="TAX", tax_group="Any", status="Blocked"), rows)
        self.assertIn(frappe._dict(item_type="BIE", tax_group="L", status="Blocked"), rows)
        code = self._item("DGI-T-TAXE-B", itype="TAX")      # no Tax tab: ERPNext keeps the template of the line
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._invoice("CLIENT PM SARL", [(code, 1, 1000, fx._itt("DGI B 16"))])
        self.assertIn("Matrice D", str(ctx.exception))
        self.assertIn("Types d'article", str(ctx.exception))

    # ---------- H10 ----------
    def test_H10_client_data_frozen(self):
        frappe.db.set_value("Customer", {"customer_name": "CLIENT PM SARL"}, "dgi_registration_no", "RCCM-AVANT")
        si = fx.make_invoice("CLIENT PM SARL", [("DGI-B-LAIT", 1, 10000)], submit=True)
        si = self.assertNormalized(si)
        snap = json.loads(si.custom_dgi_client_snapshot)
        self.assertEqual((snap["type_code"], snap["registration"]), ("PM", "RCCM-AVANT"))
        frappe.db.set_value("Customer", {"customer_name": "CLIENT PM SARL"}, "dgi_registration_no", "RCCM-APRES")
        from dgi_compliance.edef.invoice_print import dgi_invoice_context
        client = dgi_invoice_context(reload(si))["client"]
        self.assertEqual((client["type_code"], client["registration"]), ("PM", "RCCM-AVANT"))
        frappe.db.set_value("Customer", {"customer_name": "CLIENT PM SARL"}, "dgi_registration_no", None)

    # ---------- H11 ----------
    def test_H11_print_context_needs_read_permission(self):
        si = fx.make_invoice("CLIENT PM SARL", [("DGI-B-LAIT", 1, 10000)])
        frappe.db.commit()
        user = "portail.hl110@test.local"
        if not frappe.db.exists("User", user):
            frappe.get_doc({"doctype": "User", "email": user, "first_name": "Portail", "user_type": "Website User",
                            "send_welcome_email": 0}).insert(ignore_permissions=True)
            frappe.db.commit()
        from dgi_compliance.edef.invoice_print import dgi_invoice_context
        frappe.set_user(user)
        try:
            with self.assertRaises(frappe.PermissionError):
                dgi_invoice_context(si.name)
            with self.assertRaises(frappe.PermissionError):
                dgi_invoice_context({"name": si.name, "customer": "X"})
        finally:
            frappe.set_user("Administrator")
        self.assertEqual(dgi_invoice_context(si.name)["general"]["number"], si.name)

    # ---------- H12 ----------
    def test_H12_tax_category_cleanup(self):
        from dgi_compliance.edef.tax_setup import tax_category_cleanup_apply, tax_category_cleanup_preview
        loc, foreign = self._category("LOC-T12"), self._category("FOR-T12")
        b16, e = fx._itt("DGI B 16"), fx._itt("DGI E Export")
        both = self._item("DGI-T12-BOTH", taxes=[{"item_tax_template": b16, "tax_category": loc},
                                                 {"item_tax_template": e, "tax_category": foreign}])
        only = self._item("DGI-T12-FOR", taxes=[{"item_tax_template": e, "tax_category": foreign}])
        cust = fx._get_or_insert({"doctype": "Customer", "customer_name": "Client T12", "customer_type": "Company",
                                  "customer_group": "Commercial", "territory": "Congo, The Democratic Republic of the",
                                  "dgi_customer_type": "PM", "tax_id": "A1231231B", "tax_category": loc})
        cust.db_set("tax_category", loc)
        cats = json.dumps([loc, foreign])
        p = tax_category_cleanup_preview(cats, loc)
        self.assertEqual(p["main_category"], loc)
        self.assertIn("Customer", [r["doctype"] for r in p["records"]])
        self.assertEqual([(d["parent"], d["category"]) for d in p["item_tax"]["delete"]], [(both, foreign)])
        self.assertTrue(frappe.db.get_value("Customer", cust.name, "tax_category"))   # preview writes nothing
        tax_category_cleanup_apply(cats, loc, "[]")
        self.assertFalse(frappe.db.get_value("Customer", cust.name, "tax_category"))
        self.assertEqual([(r.item_tax_template, r.tax_category or "") for r in frappe.get_doc("Item", both).taxes],
                         [(b16, "")])
        self.assertEqual([(r.item_tax_template, r.tax_category or "") for r in frappe.get_doc("Item", only).taxes],
                         [(e, "")])
        self.assertTrue(frappe.db.get_value("Tax Category", loc, "disabled"))
        self.assertTrue(frappe.db.exists("DGI Gateway Event", {"event_code": "CATEGORIES_TAXE"}))

    # ---------- H13 ----------
    def test_H13_legacy_custom_fields(self):
        from dgi_compliance.edef.tax_setup import legacy_custom_fields, remove_legacy_custom_fields
        name = "Item-dgi_tax_item_type_v1"
        if not frappe.db.exists("Custom Field", name):
            frappe.get_doc({"doctype": "Custom Field", "dt": "Item", "fieldname": "dgi_tax_item_type_v1",
                            "label": "DGI Item Type", "fieldtype": "Data", "insert_after": "item_name"}) \
                .insert(ignore_permissions=True)
        code = self._item("DGI-T13-ANCIEN")
        frappe.db.set_value("Item", code, {"dgi_item_type": None, "dgi_tax_item_type_v1": "services"})
        found = {f["name"]: f for f in legacy_custom_fields()}
        self.assertIn(name, found)
        self.assertEqual((found[name]["target"], found[name]["filled"] >= 1), ("dgi_item_type", True))
        self.assertNotIn("Sales Invoice Item-dgi_line_tax_group", found)     # shipped fields are never listed
        res = remove_legacy_custom_fields([name])
        self.assertEqual(res["removed"], [name])
        self.assertEqual(frappe.db.get_value("Item", code, "dgi_item_type"), "SER")
        self.assertFalse(frappe.db.exists("Custom Field", name))
        self.assertTrue(frappe.db.has_column("Item", "dgi_tax_item_type_v1"))   # old values kept for an audit

    # ---------- H14 ----------
    def test_H14_templates_per_group(self):
        from dgi_compliance.edef.tax_setup import group_templates_create, group_templates_plan
        account = fx.acc("TVA 16%")
        try:
            plan = group_templates_plan(fx.COMPANY, account)
            by_group = {g["group"]: g for g in plan["groups"]}
            self.assertEqual(by_group["B"]["action"], "existe")
            self.assertIn(by_group["F"]["action"], ("creer", "relier"))     # "relier" when the test ran before
            res = group_templates_create(fx.COMPANY, account)
            created_f = by_group["F"]["template"]
            self.assertIn(f"{created_f} -> F", res["mapped"])
            self.assertEqual(frappe.get_doc("Item Tax Template", created_f).taxes[0].tax_rate, 16)
            settings = frappe.get_single("DGI Compliance Settings")
            self.assertIn((created_f, "F"), [(r.item_tax_template, r.edef_tax_group) for r in settings.tax_group_map])
            again = group_templates_plan(fx.COMPANY, account)
            self.assertEqual(again["to_create"], 0)
            self.assertEqual(again["to_map"], 0)
        finally:
            fx._settings()
            frappe.db.commit()

    # ---------- H15 ----------
    def test_H15_seller_nif_warning(self):
        settings = frappe.get_single("DGI Compliance Settings")
        settings.default_nif = "B2244914W"
        settings.flags.ignore_mandatory = True
        settings.save(ignore_permissions=True)
        self.assertIn("differe du NIF de la societe", _messages())

    # ---------- H16 ----------
    def test_H16_patch_idempotent(self):
        from dgi_compliance.patches.hl1_1.mise_a_niveau import execute
        count = frappe.db.count("DGI Validation Matrix")
        execute()
        self.assertEqual(frappe.db.count("DGI Validation Matrix"), count)
        self.assertFalse(frappe.db.exists("DGI Validation Matrix", {"matrix_type": MATRIX_H, "is_active": 1}))
        self.assertTrue(frappe.db.exists("DGI Gateway Event", {"event_code": "MISE_A_NIVEAU_HL_1_1_0"}))

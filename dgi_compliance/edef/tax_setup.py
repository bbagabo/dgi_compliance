"""Tax set-up tools of DGI Compliance Settings (menu DGI), reserved to the System Manager.

1. Nettoyer les categories de taxe: the tax categories (LOC, FOR...) are no longer used by the SFE and make ERPNext
   drop the item tax template of a line without any message. Preview first, then, on confirmation, the categories
   are emptied on customers, suppliers, addresses, tax templates, the Tax tab of items and item groups, POS profiles
   and draft documents, and the categories are disabled (submitted documents keep theirs, without effect).
   Tax rules are listed, never changed. The same tool removes the custom fields left by the first versions of the
   application, after copying their data to the current fields when these are empty.
2. Creer les modeles par groupe: one item tax template per DGI group (A to S), the sales templates "TVA 16 % HT"
   and "TVA 16 % TTC", and their Tax Group Mapping rows. Nothing existing is replaced.

Every change is written to the journal (DGI Gateway Event).
"""
import json
import re

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from dgi_compliance.dgi_compliance.doctype.dgi_compliance_settings.dgi_compliance_settings import get_settings

# --------------------------------------------------------------------------- #
# 1. Tax categories
# --------------------------------------------------------------------------- #

# (doctype, label) of the records whose tax category is emptied. Suppliers and purchase templates are included:
# once the Tax tab of an item has no category, a supplier still in LOC would no longer find the item's template.
CATEGORY_RECORDS = (
    ("Customer", "Clients"),
    ("Address", "Adresses"),
    ("POS Profile", "Profils PDV"),
    ("Sales Taxes and Charges Template", "Modeles de taxes de vente"),
    ("Supplier", "Fournisseurs"),
    ("Purchase Taxes and Charges Template", "Modeles de taxes d'achat"),
)
DRAFT_DOCTYPES = ("Quotation", "Sales Order", "Delivery Note", "Sales Invoice", "POS Invoice",
                  "Supplier Quotation", "Purchase Order", "Purchase Receipt", "Purchase Invoice")
LIST_LIMIT = 30


def _only_system_manager():
    frappe.only_for("System Manager")


def _parse_list(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return []
        try:
            value = json.loads(value)
        except ValueError:
            value = [v.strip() for v in value.split(",") if v.strip()]
    return [cstr(v) for v in value if cstr(v)]


def _has_category_field(doctype):
    try:
        return bool(frappe.get_meta(doctype).get_field("tax_category"))
    except Exception:
        return False


def _item_tax_plan(categories, main_category):
    """Rows of the Tax tab (items and item groups) to empty or to delete.

    On an item that has a row in the main category (or already without category), the rows of the other selected
    categories are deleted: once emptied they would compete with the main row and ERPNext would take the first one.
    On an item without such a row, the rows are only emptied."""
    rows = frappe.get_all("Item Tax", filters={"tax_category": ["in", categories]},
                          fields=["name", "parent", "parenttype", "tax_category", "item_tax_template", "idx"])
    parents = {(r.parenttype, r.parent) for r in rows}
    empty_rows = {}
    if parents:
        for r in frappe.get_all("Item Tax", filters={"parent": ["in", [p for _t, p in parents]],
                                                     "tax_category": ["in", ["", None]]},
                                fields=["parent", "parenttype", "item_tax_template"]):
            empty_rows.setdefault((r.parenttype, r.parent), []).append(r.item_tax_template)
    by_parent = {}
    for r in rows:
        by_parent.setdefault((r.parenttype, r.parent), []).append(r)
    clear, delete, review = [], [], []
    for key, prows in sorted(by_parent.items()):
        has_main = bool(empty_rows.get(key)) or any(r.tax_category == main_category for r in prows)
        kept = list(empty_rows.get(key) or [])
        for r in sorted(prows, key=lambda x: x.idx):
            entry = {"row": r.name, "doctype": r.parenttype, "parent": r.parent, "category": r.tax_category,
                     "template": r.item_tax_template}
            if has_main and r.tax_category != main_category:
                delete.append(entry)
            else:
                clear.append(entry)
                kept.append(r.item_tax_template)
        if len(set(kept)) > 1:
            review.append({"doctype": key[0], "parent": key[1], "templates": sorted(set(kept))})
    return clear, delete, review


@frappe.whitelist()
def tax_category_cleanup_preview(categories=None, main_category=None) -> dict:
    """What the cleanup would change. Nothing is written."""
    _only_system_manager()
    all_categories = frappe.get_all("Tax Category", fields=["name", "disabled"], order_by="name")
    selected = _parse_list(categories)
    if selected is None:
        selected = [c.name for c in all_categories]
    main_category = cstr(main_category) or _default_main_category(selected)
    out = {"categories": all_categories, "selected": selected, "main_category": main_category,
           "records": [], "drafts": [], "submitted": [], "tax_rules": [], "legacy_fields": legacy_custom_fields()}
    if not selected:
        return out
    for doctype, label in CATEGORY_RECORDS:
        if not _has_category_field(doctype):
            continue
        names = frappe.get_all(doctype, filters={"tax_category": ["in", selected]}, pluck="name")
        if names:
            out["records"].append({"doctype": doctype, "label": label, "count": len(names),
                                   "names": names[:LIST_LIMIT]})
    clear, delete, review = _item_tax_plan(selected, main_category)
    out["item_tax"] = {"clear": len(clear), "delete": delete[:200], "delete_count": len(delete),
                       "review": review[:LIST_LIMIT]}
    for doctype in DRAFT_DOCTYPES:
        if not _has_category_field(doctype):
            continue
        drafts = frappe.get_all(doctype, filters={"tax_category": ["in", selected], "docstatus": 0}, pluck="name")
        if drafts:
            out["drafts"].append({"doctype": doctype, "count": len(drafts), "names": drafts[:LIST_LIMIT]})
        submitted = frappe.db.count(doctype, {"tax_category": ["in", selected], "docstatus": ["!=", 0]})
        if submitted:
            out["submitted"].append({"doctype": doctype, "count": submitted})
    out["tax_rules"] = frappe.get_all("Tax Rule", filters={"tax_category": ["in", selected]},
                                      fields=["name", "tax_category", "tax_type", "priority"])
    return out


def _default_main_category(selected):
    if "LOC" in selected:
        return "LOC"
    counts = frappe.db.sql("""select tax_category, count(*) from `tabItem Tax` where tax_category in %(c)s
                              group by tax_category order by count(*) desc""", {"c": selected or [""]})
    return counts[0][0] if counts else (selected[0] if selected else "")


@frappe.whitelist(methods=["POST"])
def tax_category_cleanup_apply(categories=None, main_category=None, legacy_fields=None) -> dict:
    """Apply the cleanup shown by the preview (same arguments). Returns what was done; journalized."""
    _only_system_manager()
    selected = _parse_list(categories)
    if selected is None:
        selected = frappe.get_all("Tax Category", pluck="name")
    unknown = [c for c in selected if not frappe.db.exists("Tax Category", c)]
    if unknown:
        frappe.throw(_("Categorie de taxe inconnue : {0}.").format(", ".join(unknown)))
    main_category = cstr(main_category) or _default_main_category(selected)
    done = {"records": {}, "drafts": {}, "item_tax_cleared": 0, "item_tax_deleted": [], "disabled": [],
            "legacy_fields": {}}
    if selected:
        for doctype, _label in CATEGORY_RECORDS:
            if not _has_category_field(doctype):
                continue
            names = frappe.get_all(doctype, filters={"tax_category": ["in", selected]}, pluck="name")
            for name in names:
                frappe.db.set_value(doctype, name, "tax_category", None)
            if names:
                done["records"][doctype] = names
        clear, delete, _review = _item_tax_plan(selected, main_category)
        touched = set()
        for entry in delete:
            frappe.db.delete("Item Tax", {"name": entry["row"]})
            touched.add((entry["doctype"], entry["parent"]))
        for entry in clear:
            frappe.db.set_value("Item Tax", entry["row"], "tax_category", None, update_modified=False)
            touched.add((entry["doctype"], entry["parent"]))
        for doctype, parent in touched:
            frappe.db.set_value(doctype, parent, "modified", frappe.utils.now(), update_modified=False)
            frappe.clear_document_cache(doctype, parent)
        done["item_tax_cleared"] = len(clear)
        done["item_tax_deleted"] = delete
        for doctype in DRAFT_DOCTYPES:
            if not _has_category_field(doctype):
                continue
            drafts = frappe.get_all(doctype, filters={"tax_category": ["in", selected], "docstatus": 0}, pluck="name")
            for name in drafts:
                frappe.db.set_value(doctype, name, "tax_category", None)
            if drafts:
                done["drafts"][doctype] = drafts
        for cat in selected:
            if not cint(frappe.db.get_value("Tax Category", cat, "disabled")):
                frappe.db.set_value("Tax Category", cat, "disabled", 1)
                done["disabled"].append(cat)
    fields = _parse_list(legacy_fields) or []
    if fields:
        done["legacy_fields"] = remove_legacy_custom_fields(fields)
    frappe.db.commit()
    from dgi_compliance.gateway.events import log_event
    summary = _("Categories de taxe nettoyees par {0} : {1} ; categorie principale {2} ; fiches {3} ; lignes de "
                "l'onglet Taxe videes {4}, supprimees {5} ; brouillons {6} ; champs herites retires {7}.").format(
        frappe.session.user, ", ".join(selected) or "-", main_category or "-",
        sum(len(v) for v in done["records"].values()), done["item_tax_cleared"], len(done["item_tax_deleted"]),
        sum(len(v) for v in done["drafts"].values()), len(done["legacy_fields"].get("removed") or []))
    log_event(None, "CATEGORIES_TAXE", summary, level="Alerte", details=done)
    done["summary"] = summary
    return done


# --------------------------------------------------------------------------- #
# 1 b. Custom fields of the first versions
# --------------------------------------------------------------------------- #

_DGI_TOKEN = re.compile(r"dgi|e-?mcf|e-?def", re.I)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_]+$")
_NO_COLUMN = ("Section Break", "Column Break", "Tab Break", "HTML", "Button", "Heading", "Fold", "Table",
              "Table MultiSelect")
_ITEM_TYPES = {"BIE": "BIE", "BIEN": "BIE", "BIENS": "BIE", "SER": "SER", "SERVICE": "SER", "SERVICES": "SER",
               "TAX": "TAX", "TAXE": "TAX", "TAXES": "TAX"}
_CLIENT_TYPES = {c: c for c in ("PP", "PM", "PC", "PL", "AO")}


def _shipped_custom_fields():
    from dgi_compliance import hooks
    for entry in getattr(hooks, "fixtures", []):
        if isinstance(entry, dict) and entry.get("dt") == "Custom Field":
            for flt_ in entry.get("filters") or []:
                if len(flt_) == 3 and flt_[0] == "name" and flt_[1] == "in":
                    return set(flt_[2])
    return set()


def _legacy_target(row):
    """(target fieldname, value map or None) for the custom fields whose data has a current home."""
    token = f"{row.fieldname} {row.label or ''}".lower()
    if row.dt == "Item" and "type" in token and row.fieldname != "dgi_item_type":
        return "dgi_item_type", _ITEM_TYPES
    if row.dt == "Customer" and ("client_type" in token or "customer_type" in token or "type de client" in token
                                 or "client type" in token) and row.fieldname != "dgi_customer_type":
        return "dgi_customer_type", _CLIENT_TYPES
    if row.dt == "Customer" and ("registration" in token or "rccm" in token) and row.fieldname != "dgi_registration_no":
        return "dgi_registration_no", None
    if row.dt == "Company" and "rccm" in token and row.fieldname != "dgi_rccm":
        return "dgi_rccm", None
    if row.dt == "Company" and ("id_nat" in token or "idnat" in token or "id. nat" in token) \
            and row.fieldname != "dgi_id_nat":
        return "dgi_id_nat", None
    return None, None


def _filled_count(dt, fieldname, fieldtype):
    if fieldtype in _NO_COLUMN or not _SAFE_NAME.match(fieldname or "") or not frappe.db.has_column(dt, fieldname):
        return 0
    zero = " and `{0}` != 0".format(fieldname) if fieldtype in ("Check", "Int", "Float", "Currency", "Percent") else ""
    return frappe.db.sql(f"select count(*) from `tab{dt}` where ifnull(`{fieldname}`, '') != ''{zero}")[0][0]


def legacy_custom_fields() -> list:
    """Custom fields named after the DGI that the current version does not ship (first versions of the app)."""
    shipped = _shipped_custom_fields()
    out = []
    for row in frappe.get_all("Custom Field", fields=["name", "dt", "fieldname", "label", "fieldtype", "module"],
                              order_by="dt, idx"):
        if row.name in shipped or not _DGI_TOKEN.search(f"{row.fieldname} {row.label or ''}"):
            continue
        target, _map = _legacy_target(row)
        out.append({"name": row.name, "dt": row.dt, "fieldname": row.fieldname, "label": row.label or "",
                    "fieldtype": row.fieldtype, "module": row.module or "",
                    "filled": _filled_count(row.dt, row.fieldname, row.fieldtype), "target": target or ""})
    return out


def remove_legacy_custom_fields(names) -> dict:
    """Copy the data of the selected legacy fields to their current field when empty, then remove the fields from
    the forms. The database columns are kept: the old values stay readable for an audit."""
    from frappe.custom.doctype.property_setter.property_setter import delete_property_setter
    legacy = {f["name"]: f for f in legacy_custom_fields()}
    removed, copied, refused = [], {}, []
    for name in names:
        f = legacy.get(name)
        if not f:
            refused.append(name)
            continue
        target, value_map = _legacy_target(frappe._dict(f))
        if target and f["filled"] and frappe.db.has_column(f["dt"], target) and _SAFE_NAME.match(f["fieldname"]):
            rows = frappe.db.sql(f"""select name, `{f['fieldname']}` from `tab{f['dt']}`
                                     where ifnull(`{f['fieldname']}`, '') != '' and ifnull(`{target}`, '') = ''""")
            n = 0
            for docname, value in rows:
                value = cstr(value).strip()
                if value_map is not None:
                    value = value_map.get(value.upper())
                if value:
                    frappe.db.set_value(f["dt"], docname, target, value, update_modified=False)
                    n += 1
            if n:
                copied[name] = {"target": target, "rows": n}
        frappe.db.delete("Custom Field", {"name": name})
        delete_property_setter(f["dt"], field_name=f["fieldname"])
        frappe.clear_cache(doctype=f["dt"])
        removed.append(name)
    return {"removed": removed, "copied": copied, "refused": refused}


# --------------------------------------------------------------------------- #
# 2. One item tax template per DGI group
# --------------------------------------------------------------------------- #

GROUP_TEMPLATE_TITLES = {
    "A": "Exonéré (A)", "B": "TVA 16 % (B)", "C": "TVA 5 % (C)", "D": "Régime dérogatoire (D)",
    "E": "Exportation (E)", "F": "TVA 16 % marché public (F)", "G": "TVA 5 % marché public (G)",
    "H": "Consignation (H)", "I": "Garantie et caution (I)", "J": "Débours (J)", "K": "Non assujetti (K)",
    "L": "Prélèvement sur ventes (L)", "M": "TVA réglementée (M)", "N": "TVA spécifique (N)", "O": "TVA 1 % (O)",
    "P": "TVA 1 % marché public (P)", "Q": "TVA 8 % (Q)", "R": "TVA 8 % marché public (R)", "S": "Hors champ (S)",
}
SALES_TEMPLATES = (("TVA 16 % HT", 0), ("TVA 16 % TTC", 1))
SALES_TEMPLATE_GROUP = "B"


def _vat_account(settings, company, vat_account=None):
    if vat_account:
        if frappe.db.get_value("Account", vat_account, "company") != company:
            frappe.throw(_("Le compte {0} n'appartient pas a la societe {1}.").format(vat_account, company))
        return vat_account
    for row in (settings.get("vat_accounts") or []):
        if row.get("account_head") and (row.get("company") in (None, "", company)) \
                and frappe.db.get_value("Account", row.account_head, "company") == company:
            return row.account_head
    return None


def _group_rate(code):
    from dgi_compliance.edef.mapper import group_rate
    try:
        return flt(group_rate(code))
    except Exception:
        from dgi_compliance.edef.seed import TAX_GROUPS_FACNO
        return flt(TAX_GROUPS_FACNO[code][1])


def _template_company(doctype, name):
    return frappe.db.get_value(doctype, name, "company") if name else None


def group_templates_plan(company, vat_account=None, sales_templates=1) -> dict:
    from dgi_compliance.edef.seed import TAX_GROUPS
    settings = get_settings()
    if not company or not frappe.db.exists("Company", company):
        frappe.throw(_("Choisissez la societe."))
    account = _vat_account(settings, company, vat_account)
    abbr = frappe.get_cached_value("Company", company, "abbr")
    mapped = {}
    for row in (settings.get("tax_group_map") or []):
        itt = row.get("item_tax_template")
        if itt and _template_company("Item Tax Template", itt) == company:
            mapped.setdefault(row.edef_tax_group, []).append(itt)
    mapped_templates = {t: g for g, ts in mapped.items() for t in ts}
    groups = []
    for code in TAX_GROUPS:
        title = GROUP_TEMPLATE_TITLES[code]
        name = f"{title} - {abbr}"
        rate = _group_rate(code)
        if mapped.get(code):
            groups.append({"group": code, "action": "existe", "template": mapped[code][0], "rate": rate})
        elif frappe.db.exists("Item Tax Template", name):
            other = mapped_templates.get(name)
            groups.append({"group": code, "action": "conflit" if other else "relier", "template": name,
                           "rate": rate, "other_group": other})
        else:
            groups.append({"group": code, "action": "creer", "template": name, "title": title, "rate": rate})
    sales = []
    if cint(sales_templates):
        mapped_stt = {row.get("sales_taxes_template") for row in (settings.get("tax_group_map") or [])
                      if row.get("sales_taxes_template")}
        for title, included in SALES_TEMPLATES:
            name = f"{title} - {abbr}"
            if frappe.db.exists("Sales Taxes and Charges Template", name):
                sales.append({"template": name, "action": "existe" if name in mapped_stt else "relier",
                              "included": included})
            else:
                sales.append({"template": name, "title": title, "action": "creer", "included": included})
    return {"company": company, "vat_account": account, "groups": groups, "sales": sales,
            "to_create": sum(1 for g in groups + sales if g["action"] == "creer"),
            "to_map": sum(1 for g in groups + sales if g["action"] in ("creer", "relier"))}


@frappe.whitelist()
def group_templates_preview(company, vat_account=None, sales_templates=1) -> dict:
    _only_system_manager()
    return group_templates_plan(company, vat_account, sales_templates)


@frappe.whitelist(methods=["POST"])
def group_templates_create(company, vat_account=None, sales_templates=1) -> dict:
    """Create what the preview shows as 'creer' and map what it shows as 'creer' or 'relier'. Journalized."""
    _only_system_manager()
    plan = group_templates_plan(company, vat_account, sales_templates)
    account = plan["vat_account"]
    if plan["to_create"] and not account:
        frappe.throw(_("Compte de TVA introuvable pour la societe {0} : renseignez-le dans DGI Compliance Settings "
                       "> VAT Accounts, ou choisissez-le dans la fenetre.").format(company))
    created, mapped = [], []
    settings = frappe.get_single("DGI Compliance Settings")
    for g in plan["groups"]:
        if g["action"] == "creer":
            doc = frappe.get_doc({"doctype": "Item Tax Template", "title": g["title"], "company": company,
                                  "taxes": [{"tax_type": account, "tax_rate": g["rate"]}]})
            doc.insert()
            g["template"] = doc.name
            created.append(doc.name)
        if g["action"] in ("creer", "relier"):
            settings.append("tax_group_map", {"item_tax_template": g["template"], "edef_tax_group": g["group"],
                                              "priority": 10})
            mapped.append(f"{g['template']} -> {g['group']}")
    for s in plan["sales"]:
        if s["action"] == "creer":
            doc = frappe.get_doc({
                "doctype": "Sales Taxes and Charges Template", "title": s["title"], "company": company,
                "taxes": [{"charge_type": "On Net Total", "account_head": account, "rate": 16,
                           "description": "TVA 16 %", "included_in_print_rate": s["included"]}]})
            doc.insert()
            s["template"] = doc.name
            created.append(doc.name)
        if s["action"] in ("creer", "relier"):
            settings.append("tax_group_map", {"sales_taxes_template": s["template"],
                                              "edef_tax_group": SALES_TEMPLATE_GROUP, "priority": 20})
            mapped.append(f"{s['template']} -> {SALES_TEMPLATE_GROUP}")
    if mapped:
        settings.flags.ignore_mandatory = True
        settings.save()
    frappe.db.commit()
    from dgi_compliance.gateway.events import log_event
    log_event(None, "MODELES_PAR_GROUPE", _("Modeles de taxe par groupe ({0}) par {1} : {2} cree(s), {3} "
                                             "correspondance(s) ajoutee(s).").format(
        company, frappe.session.user, len(created), len(mapped)), level="Info",
        details={"created": created, "mapped": mapped, "plan": plan})
    return {"created": created, "mapped": mapped, "plan": plan}

"""Seed the STATIC e-DEF catalogs (protocol constants, identical for every taxpayer) so the
reference data is present right after install/update without needing the network or a token.

Account-specific / evolving data (tax group VALUES, currency rates, points de vente) is NOT
seeded here on purpose: it is pulled live by dgi_compliance.edef.sync. Seeding is insert-only:
it never overwrites a value already refreshed from the DGI server or edited by an administrator.
"""
import frappe

# Source: GET /api/info/{invoiceTypes,paymentTypes,clientTypes,referenceTypes,itemTypes}
STATIC_CATALOGS = {
    "Invoice Type": [
        ("FV", "Facture de vente"),
        ("FT", "Facture d'acompte ou d'avance"),
        ("FA", "Facture d'avoir"),
        ("EV", "Facture de vente a l'exportation"),
        ("ET", "Facture d'acompte ou d'avance a l'exportation"),
        ("EA", "Facture d'avoir a l'exportation"),
    ],
    "Payment Type": [
        ("ESPECES", "ESPECES"),
        ("MOBILEMONEY", "MOBILE MONEY"),
        ("VIREMENT", "VIREMENT"),
        ("CARTEBANCAIRE", "CARTE BANCAIRE"),
        ("CHEQUES", "CHEQUES"),
        ("CREDIT", "CREDIT"),
        ("AUTRE", "AUTRE"),
    ],
    "Client Type": [
        ("PP", "Personne physique"),
        ("PM", "Personne morale"),
        ("PC", "Personne physique commercante"),
        ("PL", "Profession liberale"),
        ("AO", "Ambassades et organisations internationales"),
    ],
    "Reference Type": [
        ("COR", "Correction"),
        ("RAN", "Annulation"),
        ("RAM", "Avoir suite reprise"),
        ("RRR", "Remise, ristourne, rabais"),
    ],
    "Item Type": [
        ("BIE", "Biens"),
        ("SER", "Services"),
        ("TAX", "Taxes et redevances"),
    ],
}


def seed_static_catalogs(force: bool = False) -> dict:
    """Insert the static catalogs if missing. With force=True, also refresh their descriptions.
    Returns counts per category."""
    counts = {}
    for category, rows in STATIC_CATALOGS.items():
        n = 0
        for code, desc in rows:
            name = f"{category}::{code}"
            if frappe.db.exists("DGI Reference Value", name):
                if force:
                    frappe.db.set_value("DGI Reference Value", name, "description", desc)
                continue
            frappe.get_doc({
                "doctype": "DGI Reference Value",
                "category": category, "code": code, "description": desc,
            }).insert(ignore_permissions=True)
            n += 1
        counts[category] = n
    frappe.db.commit()
    return counts


# --------------------------------------------------------------------------- #
# Dedicated mapping DocTypes (insert-only; never clobbers user edits)
# --------------------------------------------------------------------------- #

ITEM_TYPES = [
    ("BIE", "Biens"),
    ("SER", "Services"),
    ("TAX", "Taxes et redevances"),
]

# code, description, is_export, is_prepayment, is_credit_note, requires_reference
INVOICE_TYPES = [
    ("FV", "Facture de vente", 0, 0, 0, 0),
    ("FT", "Facture d'acompte ou d'avance", 0, 1, 0, 0),
    ("FA", "Facture d'avoir", 0, 0, 1, 1),
    ("EV", "Facture de vente a l'exportation", 1, 0, 0, 0),
    ("ET", "Facture d'acompte ou d'avance a l'exportation", 1, 1, 0, 0),
    ("EA", "Facture d'avoir a l'exportation", 1, 0, 1, 1),
]

# Matrix B defaults: code, desc, [bill, vat, contact, address, phone, email, registration]
_M = "Mandatory"
_O = "Optional"
# Annexe "Types du client" (SFE fev. 2026): PP all optional; PM denomination + NIF; PC and PL
# name + NIF; AO name (+ exemption reference, enforced through Commentaire A).
CUSTOMER_TYPES = [
    ("PP", "Personne physique",                           [_O, _O, _O, _O, _O, _O, _O]),
    ("PM", "Personne morale",                             [_M, _M, _O, _O, _O, _O, _O]),
    ("PC", "Personne physique commercante",               [_M, _M, _O, _O, _O, _O, _O]),
    ("PL", "Profession liberale",                         [_M, _M, _O, _O, _O, _O, _O]),
    ("AO", "Ambassades et organisations internationales", [_M, _O, _O, _O, _O, _O, _O]),
]
# Defaults shipped up to v4.0.0 (used by the v5 patch to update untouched records only).
CUSTOMER_TYPES_V4 = {
    "PP": [_O, _O, _O, _O, _O, _O, _O],
    "PM": [_M, _M, _M, _M, _M, _M, _M],
    "PC": [_M, _M, _M, _M, _M, _M, _O],
    "PL": [_M, _M, _M, _M, _M, _M, _M],
    "AO": [_M, _O, _M, _O, _O, _O, _M],
}
_REQ_ORDER = ["req_bill_to_name", "req_vat_reg_no", "req_contact", "req_address",
              "req_phone", "req_email", "req_registration_no"]

TAX_GROUPS = list("ABCDEFGHIJKLMNOPQRS")          # 19 applicable groups (specifications v2)
RESERVED_TAX_GROUPS = list("TUVWXYZ")              # "Reserve 1..7": present, inactive, never usable

# RDC FACNO - Groupes de taxation v2.0 (octobre 2026), Note de service n°01/209 (SFE 1.1.12):
# code -> (description, rate %, is_vat). Groups T-Z are reserved (RESERVED_TAX_GROUPS).
TAX_GROUPS_FACNO = {
    "A": ("Exonere", 0, 0),
    "B": ("Taxable 16%", 16, 1),
    "C": ("Taxable 5%", 5, 1),
    "D": ("Regimes derogatoires TVA", 0, 0),
    "E": ("Exportation et operations assimilees", 0, 1),
    "F": ("TVA marche public a financement exterieur (16%)", 16, 1),
    "G": ("TVA marche public a financement exterieur (5%)", 5, 1),
    "H": ("Consignation / deconsignation d'emballage", 0, 0),
    "I": ("Garantie et caution", 0, 0),
    "J": ("Debours", 0, 0),
    "K": ("Operations realisees par les non-assujettis", 0, 0),
    "L": ("Prelevements sur ventes", 0, 0),
    "M": ("Ventes reglementees avec TVA specifique", 0, 0),
    "N": ("TVA specifique", 0, 1),
    "O": ("Taxable 1%", 1, 1),
    "P": ("TVA marche public a financement exterieur (1%)", 1, 1),
    "Q": ("Taxable 8%", 8, 1),
    "R": ("TVA marche public a financement exterieur (8%)", 8, 1),
    "S": ("Hors champ", 0, 0),
}

# Matrix G default: native ERPNext Customer Type -> allowed DGI types (is_default flag)
# Company (Societe) => PM only; Individual (Individuel) => PP (default) or PL.
CUSTOMER_TYPE_MAP = [
    ("Company", "PM", 1),
    ("Company", "AO", 0),
    ("Individual", "PP", 1),
    ("Individual", "PC", 0),
    ("Individual", "PL", 0),
]


def _insert_if_missing(doctype, name, values):
    if frappe.db.exists(doctype, name):
        return 0
    frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
    return 1


def seed_mapping_doctypes(force: bool = False) -> dict:
    counts = {"item_types": 0, "invoice_types": 0, "customer_types": 0, "tax_groups": 0}
    for code, desc in ITEM_TYPES:
        counts["item_types"] += _insert_if_missing(
            "DGI Item Type", code, {"code": code, "description": desc, "source": "Static"})
    for code, desc, exp, pre, cre, ref in INVOICE_TYPES:
        counts["invoice_types"] += _insert_if_missing(
            "DGI Invoice Type", code,
            {"code": code, "description": desc, "source": "Static",
             "is_export": exp, "is_prepayment": pre, "is_credit_note": cre, "requires_reference": ref})
    for code, desc, reqs in CUSTOMER_TYPES:
        values = {"code": code, "description": desc, "source": "Static"}
        values.update(dict(zip(_REQ_ORDER, reqs)))
        counts["customer_types"] += _insert_if_missing("DGI Customer Type", code, values)
    for code in TAX_GROUPS:
        desc, rate, is_vat = TAX_GROUPS_FACNO[code]
        counts["tax_groups"] += _insert_if_missing(
            "DGI Tax Group", code, {"code": code, "description": desc, "rate": rate, "is_vat": is_vat,
                                    "is_active": 1, "source": "Static"})
    for n, code in enumerate(RESERVED_TAX_GROUPS, start=1):
        counts["tax_groups"] += _insert_if_missing(
            "DGI Tax Group", code, {"code": code, "description": f"Reserve {n}", "rate": 0, "is_vat": 0,
                                    "is_active": 0, "is_reserved": 1, "source": "Static"})
    frappe.db.commit()
    return counts


def seed_customer_type_mapping(force: bool = False) -> dict:
    """Populate DGI Compliance Settings -> Customer Type Mapping with sensible defaults.
    Insert-only: skipped when the administrator already configured at least one row."""
    settings = frappe.get_single("DGI Compliance Settings")
    if settings.get("customer_type_map") and not force:
        return {"skipped": True}
    if force:
        settings.set("customer_type_map", [])
    n = 0
    for native, dgi_code, is_default in CUSTOMER_TYPE_MAP:
        if not frappe.db.exists("DGI Customer Type", dgi_code):
            continue
        settings.append("customer_type_map", {
            "erpnext_customer_type": native, "dgi_customer_type": dgi_code, "is_default": is_default})
        n += 1
    settings.flags.ignore_mandatory = True
    settings.save(ignore_permissions=True)
    frappe.db.commit()
    return {"seeded": n}


# --------------------------------------------------------------------------- #
# Default validation matrices (D-F). Seeded only when the table is empty,
# so user customisations are never overwritten on migrate.
# --------------------------------------------------------------------------- #

# Matrix D: DGI table "Types d'article" (FACNO groupes de taxation v2.0). (item_type, tax_group, status, message)
# BIE and SER in any group but L and N; TAX only in L (prelevements sur ventes) and N (TVA specifique).
# The same rule is also checked by the SFE before every normalization (edef.calc.item_type_group_error).
_MSG_TAX_ONLY = "les groupes L et N n'acceptent que des articles de type TAX (tableau DGI 'Types d'article')."
_MSG_TAX_LN = "un article de type TAX n'est admis qu'en groupe L ou N (tableau DGI 'Types d'article')."
MATRIX_D_ROWS = [
    ("BIE", "Any", "Allow", None), ("SER", "Any", "Allow", None),
    ("BIE", "L", "Blocked", _MSG_TAX_ONLY), ("BIE", "N", "Blocked", _MSG_TAX_ONLY),
    ("SER", "L", "Blocked", _MSG_TAX_ONLY), ("SER", "N", "Blocked", _MSG_TAX_ONLY),
    ("TAX", "Any", "Blocked", _MSG_TAX_LN), ("TAX", "L", "Allow", None), ("TAX", "N", "Allow", None),
]
# Shipped up to HL v1.0.0 (replaced by the DGI table above when still untouched).
MATRIX_D_ROWS_V1 = [("All", "Any", "Allow")]

# Matrix H: invoice type x tax group (invoice_type, tax_group, status, enforcement). The DGI texts give no explicit
# rule: the grid follows from the definition of group E (exportation et operations assimilees). Installed
# INACTIVE: an administrator activates the rows in DGI Validation Matrix once the grid is confirmed.
_EXPORT_WARN = ("H", "I", "J", "L", "S")
_EXPORT_REFUSED = ("A", "B", "C", "D", "F", "G", "K", "M", "N", "O", "P", "Q", "R")
_MSG_E_LOCAL = "le groupe E (exportation) est reserve aux factures EV, ET et EA."
_MSG_EXPORT_REFUSED = "groupe refuse sur une facture a l'exportation : utilisez le groupe E."
_MSG_EXPORT_WARN = "groupe inhabituel sur une facture a l'exportation : verifiez la ligne."
MATRIX_H_ROWS = (
    [(t, "E", "Blocked", "Block", _MSG_E_LOCAL) for t in ("FV", "FT", "FA")]
    + [(t, "E", "Allow", "Block", None) for t in ("EV", "ET", "EA")]
    + [(t, g, "Blocked", "Warn", _MSG_EXPORT_WARN) for t in ("EV", "ET", "EA") for g in _EXPORT_WARN]
    + [(t, g, "Blocked", "Block", _MSG_EXPORT_REFUSED) for t in ("EV", "ET", "EA") for g in _EXPORT_REFUSED]
)

# Matrix E: (invoice_type, item_type, status)
# v5.5.2: a credit note (FA/EA) may carry TAX lines (groups L and N): it repeats the lines of the original
# invoice, and Matrix F already allows RRR x TAX. Until v5.5.1 "FA/EA x TAX = Blocked" made it impossible to
# cancel or credit an invoice with a prelevement sur ventes (L) or a TVA specifique (N).
MATRIX_E_ROWS = [
    ("FA", "BIE", "Allow"), ("FA", "SER", "Allow"), ("FA", "TAX", "Allow"),
    ("EA", "BIE", "Allow"), ("EA", "SER", "Allow"), ("EA", "TAX", "Allow"),
]

# Matrix F: (credit_nature, item_type, status)
MATRIX_F_ROWS = [
    ("COR", "All", "Allow"), ("RAN", "All", "Allow"), ("RAM", "All", "Allow"),
    ("RRR", "BIE", "Allow"), ("RRR", "SER", "Allow"), ("RRR", "TAX", "Allow"),
]

MATRIX_D = "D - Item Type / Tax Group"
MATRIX_E = "E - Prepayment / Item Type"
MATRIX_F = "F - Credit Nature / Item Type"
MATRIX_H = "H - Invoice Type / Tax Group"


def seed_matrix_d(active: int = 1) -> int:
    n = 0
    for itm, tg, status, msg in MATRIX_D_ROWS:
        frappe.get_doc({"doctype": "DGI Validation Matrix", "matrix_type": MATRIX_D,
                        "item_type": itm, "tax_group": tg, "status": status, "enforcement": "Block",
                        "message": msg, "is_active": active}).insert(ignore_permissions=True)
        n += 1
    return n


def seed_matrix_h() -> int:
    """Matrix H rows, inactive. Insert-only: skipped once any matrix H row exists."""
    if frappe.db.exists("DGI Validation Matrix", {"matrix_type": MATRIX_H}):
        return 0
    n = 0
    for it, tg, status, enforcement, msg in MATRIX_H_ROWS:
        frappe.get_doc({"doctype": "DGI Validation Matrix", "matrix_type": MATRIX_H,
                        "invoice_type": it, "tax_group": tg, "status": status, "enforcement": enforcement,
                        "message": msg, "is_active": 0}).insert(ignore_permissions=True)
        n += 1
    return n


def seed_validation_matrix(force: bool = False) -> dict:
    if not force and frappe.db.count("DGI Validation Matrix") > 0:
        return {"skipped": True}
    n = seed_matrix_d()
    for it, itm, status in MATRIX_E_ROWS:
        frappe.get_doc({"doctype": "DGI Validation Matrix", "matrix_type": MATRIX_E,
                        "invoice_type": it, "item_type": itm,
                        "status": status, "enforcement": "Block", "is_active": 1}).insert(ignore_permissions=True)
        n += 1
    for nat, itm, status in MATRIX_F_ROWS:
        frappe.get_doc({"doctype": "DGI Validation Matrix", "matrix_type": MATRIX_F,
                        "credit_nature": nat, "item_type": itm,
                        "status": status, "enforcement": "Block", "is_active": 1}).insert(ignore_permissions=True)
        n += 1
    n += seed_matrix_h()
    frappe.db.commit()
    return {"seeded": n}


def seed_all(force: bool = False) -> dict:
    return {
        "reference_values": seed_static_catalogs(force=force),
        "mapping": seed_mapping_doctypes(force=force),
        "customer_type_mapping": seed_customer_type_mapping(force=force),
        "matrix": seed_validation_matrix(force=force),
    }


# Default currency matrix: local CDF allowed everywhere; USD allowed (ERPNext rate). Insert-only.
CURRENCY_RULES = [
    ("CDF", "Any", 1, "ERPNext"),
    ("USD", "Any", 1, "ERPNext"),
]


def seed_currency_rules(force: bool = False) -> dict:
    """Populate DGI Compliance Settings -> Currency Rules with sensible defaults.
    Insert-only: skipped once the administrator has configured at least one rule."""
    settings = frappe.get_single("DGI Compliance Settings")
    if settings.get("currency_rules") and not force:
        return {"skipped": True}
    if force:
        settings.set("currency_rules", [])
    n = 0
    for ccy, itype, allowed, src in CURRENCY_RULES:
        if not frappe.db.exists("Currency", ccy):
            continue
        settings.append("currency_rules", {
            "currency": ccy, "invoice_type": itype, "is_allowed": allowed, "rate_source": src})
        n += 1
    settings.flags.ignore_mandatory = True
    settings.save(ignore_permissions=True)
    frappe.db.commit()
    return {"seeded": n}


DEFAULT_PRINT_FORMAT = "DGI Facture Normalisee"


def set_default_print_format(print_format: str = DEFAULT_PRINT_FORMAT):
    """Make the normalized invoice format the default Print Format for Sales Invoice, via a Property Setter
    (DocType-level 'default_print_format'). This is the standard, upgrade-safe Frappe mechanism:
    it does NOT modify any ERPNext core file, GL, stock or validation - it only changes which
    print format is pre-selected. Reversible by deleting the Property Setter."""
    if not frappe.db.exists("Print Format", print_format):
        return {"skipped": "print format missing"}
    try:
        from frappe.custom.doctype.property_setter.property_setter import make_property_setter
        make_property_setter("Sales Invoice", None, "default_print_format", print_format,
                             "Data", for_doctype=True, validate_fields_for_doctype=False)
        frappe.db.commit()
        return {"default_print_format": print_format}
    except Exception as e:
        frappe.log_error(title="[DGI] set_default_print_format", message=str(e))
        return {"error": str(e)}


def show_item_tax_template_column() -> bool:
    """Item tax template shown as a column of the invoice lines (property setter, created once: an administrator
    may remove it). Returns True when created."""
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter
    if frappe.db.exists("Property Setter", {"doc_type": "Sales Invoice Item", "field_name": "item_tax_template",
                                            "property": "in_list_view"}):
        return False
    make_property_setter("Sales Invoice Item", "item_tax_template", "in_list_view", 1, "Check",
                         validate_fields_for_doctype=False)
    if not frappe.db.exists("Property Setter", {"doc_type": "Sales Invoice Item", "field_name": "item_tax_template",
                                                "property": "columns"}):
        make_property_setter("Sales Invoice Item", "item_tax_template", "columns", 2, "Int",
                             validate_fields_for_doctype=False)
    return True


def ensure_mcf_agent_role():
    """v4.0: role used by the local MCF agent's API user (idempotent)."""
    if not frappe.db.exists("Role", "DGI MCF Agent"):
        frappe.get_doc({"doctype": "Role", "role_name": "DGI MCF Agent",
                        "desk_access": 0}).insert(ignore_permissions=True)


def after_install():
    ensure_mcf_agent_role()
    seed_static_catalogs()
    seed_mapping_doctypes()
    seed_customer_type_mapping()
    seed_validation_matrix()
    seed_currency_rules()
    set_default_print_format()
    show_item_tax_template_column()
    # v5.4.2: reports X / Z without the rows at zero (a Check of a Single has no stored default)
    from dgi_compliance.patches.v5_4.rapports_par_pdv import execute as report_defaults
    report_defaults()

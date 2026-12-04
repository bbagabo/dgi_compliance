"""HL v1.1.0 - update of an installed site. Idempotent, never deletes data, never overrides an administrator's choice.

  * custom fields: "Groupe DGI" on the invoice lines, client data frozen at normalization;
  * Matrix D: the DGI table "Types d'article" replaces the permissive row shipped up to HL v1.0.0, when that row is
    still the only, untouched one (a matrix D written by an administrator is left as it is);
  * Matrix H (invoice type x tax group): default grid installed INACTIVE;
  * settings: "Facture sans aucune taxe" = Bloquer, "Groupe D pour un client autre que AO" = Avertir, when empty;
  * invoice grid: the item tax template is shown as a column (property setter, only when none exists);
  * normalized invoices: the client data printed from other records (DGI type, registration number, city,
    country) are frozen on the invoice with their current values.
The tax categories and the custom fields of the first versions are NOT touched here: they are removed with the
manual tool DGI > Nettoyer les categories de taxe (preview, then confirmation). The result is written to the
journal (DGI Gateway Event, MISE_A_NIVEAU_HL_1_1_0).
"""
import frappe


def execute():
    from frappe.utils.fixtures import sync_fixtures
    sync_fixtures("dgi_compliance")
    frappe.clear_cache(doctype="Sales Invoice")
    frappe.clear_cache(doctype="Sales Invoice Item")
    notes = []
    notes += _matrix_d()
    notes += _matrix_h()
    notes += _settings()
    notes += _grid_columns()
    notes += _client_snapshots()
    frappe.db.commit()
    from dgi_compliance.gateway.events import log_event
    log_event(None, "MISE_A_NIVEAU_HL_1_1_0", "Mise a jour HL v1.1.0 : " + ("; ".join(notes) or "rien a faire") + ".",
              level="Info", details={"notes": notes})


def _matrix_d():
    from dgi_compliance.edef.seed import MATRIX_D, seed_matrix_d
    rows = frappe.get_all("DGI Validation Matrix", filters={"matrix_type": MATRIX_D},
                          fields=["name", "item_type", "tax_group", "status", "message", "priority", "is_active"])
    untouched = (len(rows) == 1 and (rows[0].item_type or "All") == "All" and (rows[0].tax_group or "Any") == "Any"
                 and rows[0].status == "Allow" and not (rows[0].message or "").strip() and not rows[0].priority)
    if rows and not untouched:
        return ["matrice D personnalisee : non modifiee"]
    for r in rows:
        frappe.db.set_value("DGI Validation Matrix", r.name, {
            "is_active": 0, "notes": "Remplacee en HL v1.1.0 par le tableau DGI 'Types d'article'."},
            update_modified=False)
    n = seed_matrix_d()
    return [f"matrice D : tableau DGI 'Types d'article' ({n} regles), ancienne regle permissive desactivee"]


def _matrix_h():
    from dgi_compliance.edef.seed import seed_matrix_h
    n = seed_matrix_h()
    return [f"matrice H : {n} regles installees, inactives"] if n else []


def _settings():
    notes = []
    for field, value in (("no_tax_invoice_action", "Bloquer"), ("group_d_non_ao_action", "Avertir")):
        if not frappe.db.get_single_value("DGI Compliance Settings", field):
            frappe.db.set_single_value("DGI Compliance Settings", field, value)
            notes.append(f"{field} = {value}")
    return notes


def _grid_columns():
    from dgi_compliance.edef.seed import show_item_tax_template_column
    return ["grille des lignes : colonne 'Modele de taxe d'article' affichee"] if show_item_tax_template_column() else []


def _client_snapshots():
    from dgi_compliance.edef.invoice_print import client_snapshot_json
    names = frappe.get_all("Sales Invoice", filters={"custom_dgi_code_def": ["is", "set"],
                                                     "custom_dgi_client_snapshot": ["is", "not set"]}, pluck="name")
    for name in names:
        doc = frappe.get_doc("Sales Invoice", name)
        frappe.db.set_value("Sales Invoice", name, "custom_dgi_client_snapshot", client_snapshot_json(doc),
                            update_modified=False)
    return [f"{len(names)} facture(s) normalisee(s) : donnees client figees"] if names else []

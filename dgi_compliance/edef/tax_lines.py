"""Tax lines of a Sales Invoice, before the DGI controls.

* Export invoice: every BIE / SER line takes the item tax template mapped to group E (exportation).
* Computed DGI group on each line (column "Groupe DGI", read only).
* Item tax template that ERPNext did not apply (tax category, net price bounds, validity date): refused.
* Invoice without any tax: refused, unless the settings send it in the Default Tax Group.

ERPNext core is not modified: the export template is set on the line and the totals are recalculated with the
standard ERPNext calculation, without its item-template check (which would put back the item's own template).
"""
import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate

from dgi_compliance.dgi_compliance.doctype.dgi_compliance_settings.dgi_compliance_settings import get_settings

EXPORT_GROUP = "E"
# Groups an export line keeps (consignation, guarantee, disbursement, prelevement sur ventes, hors champ):
# the default grid of matrix H only warns for them on EV / ET / EA.
EXPORT_KEPT_GROUPS = ("E", "H", "I", "J", "L", "S")
NO_TAX_BLOCK = "Bloquer"
NO_TAX_DEFAULT = "Groupe par defaut"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _item_type(item_code):
    from dgi_compliance.edef.matrix import resolve_item_type
    return resolve_item_type(item_code)


def _hors_champ(item_code):
    from dgi_compliance.edef.mapper import _is_hors_champ
    return _is_hors_champ(item_code)


def line_group(doc, it, settings):
    """DGI group of a line as sent at normalization, or "" when the line has no mapping yet."""
    from dgi_compliance.edef.mapper import HORS_CHAMP_GROUP
    if _hors_champ(it.get("item_code")):
        return HORS_CHAMP_GROUP
    return settings.tax_group_for_invoice(doc, it, strict=True) or ""


def export_item_tax_template(settings, company):
    """First active item tax template of the company mapped to group E (Tax Group Mapping, priority order)."""
    for row in settings.tax_group_rows():
        itt = row.get("item_tax_template")
        if row.get("edef_tax_group") != EXPORT_GROUP or not itt:
            continue
        values = frappe.db.get_value("Item Tax Template", itt, ["disabled", "company"], as_dict=True)
        if values and not values.disabled and values.company == company:
            return itt
    return None


def _recalculate_without_template_check(doc):
    """Standard ERPNext totals, without the step that replaces an item tax template absent from the item.

    The hook runs after the ERPNext `validate`, so the values derived from the totals are set again too:
    commission, contribution, payment schedule (amounts from the portions) and amounts in words."""
    from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

    class _KeepTemplates(calculate_taxes_and_totals):
        def validate_item_tax_template(self):
            return

    _KeepTemplates(doc)
    for method in ("calculate_commission", "calculate_contribution", "set_total_in_words"):
        if hasattr(doc, method):
            getattr(doc, method)()
    if not doc.get("is_return") and doc.get("payment_schedule") and hasattr(doc, "set_payment_schedule"):
        doc.set_payment_schedule()


# --------------------------------------------------------------------------- #
# validate hook (before the matrices)
# --------------------------------------------------------------------------- #

def prepare_tax_lines(doc, method=None):
    """`validate` of Sales Invoice: export templates, then the computed group of each line."""
    settings = get_settings()
    if not settings.enabled:
        return
    apply_export_templates(doc, settings)
    for it in (doc.get("items") or []):
        it.dgi_line_tax_group = line_group(doc, it, settings)


def apply_export_templates(doc, settings=None):
    """'Facture a l'exportation' ticked: BIE / SER lines take the template mapped to group E.

    TAX lines (L, N), hors champ lines (S) and lines already in E, H, I or J are left as they are. Credit notes
    keep the lines of the original invoice. Idempotent: ERPNext puts the item's own template back at each save,
    and this hook sets the export template again before the controls and the normalization."""
    settings = settings or get_settings()
    if not doc.get("custom_dgi_export") or doc.get("is_return"):
        return []
    lines = []
    for it in (doc.get("items") or []):
        if _item_type(it.get("item_code")) == "TAX" or _hors_champ(it.get("item_code")):
            continue
        if (settings.tax_group_for_invoice(doc, it, strict=True) or "") in EXPORT_KEPT_GROUPS:
            continue
        lines.append(it)
    if not lines:
        return []
    template = export_item_tax_template(settings, doc.company)
    if not template:
        frappe.throw(
            _("Facture a l'exportation : aucun modele de taxe d'article de la societe {0} n'est relie au groupe E "
              "(exportation) dans DGI Compliance Settings > Tax Group Mapping. Creez-le (DGI > Creer les modeles "
              "par groupe) ou decochez 'Facture a l'exportation'.").format(doc.company),
            title=_("Facture a l'exportation"))
    changed = [it for it in lines if it.get("item_tax_template") != template]
    for it in lines:
        it.item_tax_template = template
    _recalculate_without_template_check(doc)
    if changed and not frappe.flags.in_test:
        frappe.msgprint(
            _("Facture a l'exportation : le modele de taxe '{0}' (groupe E) est pose sur la ou les lignes #{1}.").format(
                template, ", #".join(str(it.get("idx")) for it in changed)),
            indicator="blue", title=_("Facture a l'exportation"), alert=True)
    return [it.get("idx") for it in changed]


# --------------------------------------------------------------------------- #
# Legal controls (matrix.legal_controls)
# --------------------------------------------------------------------------- #

def _item_tax_rows(item_code):
    """Rows of the Tax tab of the item, else of the first item group (walking up) that has some, as ERPNext."""
    item = frappe.get_cached_doc("Item", item_code)
    if item.get("taxes"):
        return list(item.taxes)
    group = item.get("item_group")
    while group:
        gdoc = frappe.get_cached_doc("Item Group", group)
        if gdoc.get("taxes"):
            return list(gdoc.taxes)
        group = gdoc.get("parent_item_group")
    return []


def _why_not_applied(doc, it, rows):
    """None when one of the item's templates applies to this invoice (ERPNext rules), else the reasons."""
    posting = getdate(doc.get("posting_date") or frappe.utils.nowdate())
    category = cstr(doc.get("tax_category"))
    net = flt(it.get("base_net_rate") or it.get("base_rate"))
    reasons = []
    for row in rows:
        tpl = row.get("item_tax_template")
        values = frappe.db.get_value("Item Tax Template", tpl, ["disabled", "company"], as_dict=True) if tpl else None
        if not values:
            continue
        if values.disabled or values.company != doc.get("company"):
            reasons.append(_("modele {0} desactive ou d'une autre societe").format(tpl))
            continue
        if row.get("valid_from") and getdate(row.valid_from) > posting:
            reasons.append(_("modele {0} valable a partir du {1}").format(tpl, frappe.utils.formatdate(row.valid_from)))
            continue
        if flt(row.get("maximum_net_rate")) and not (flt(row.get("minimum_net_rate")) <= net
                                                     <= flt(row.get("maximum_net_rate"))):
            reasons.append(_("modele {0} limite aux prix nets de {1} a {2} (prix de la ligne : {3})").format(
                tpl, flt(row.get("minimum_net_rate")), flt(row.get("maximum_net_rate")), net))
            continue
        if cstr(row.get("tax_category")) != category:
            reasons.append(_("modele {0} prevu pour la categorie de taxe '{1}', la facture est en '{2}'").format(
                tpl, cstr(row.get("tax_category")) or _("vide"), category or _("vide")))
            continue
        return None          # this row applies: the line was left without template on purpose
    return reasons or None


def evaluate_item_tax_templates(doc, settings=None):
    """Hard controls on the item tax templates of the lines.

    1. The item has tax templates, but none applies to this invoice (tax category, net price bounds, validity
       date): ERPNext leaves the line without template and the line would change group without any message.
    2. Invoice without any tax (no line template, no invoice template, no tax row): the line would be sent in the
       Default Tax Group (A, exonere by default). Refused unless the settings say 'Groupe par defaut'.
    Credit notes linked to their original invoice repeat its lines and are not checked again."""
    settings = settings or get_settings()
    if doc.get("is_return") and doc.get("return_against"):
        return []
    from dgi_compliance.edef.matrix import _hard
    out, flagged = [], set()
    for it in (doc.get("items") or []):
        if it.get("item_tax_template") or not it.get("item_code") or _hors_champ(it.get("item_code")):
            continue
        rows = _item_tax_rows(it.get("item_code"))
        if not rows:
            continue
        reasons = _why_not_applied(doc, it, rows)
        if reasons:
            flagged.add(it.get("idx"))
            out.append(_hard("Modele de taxe", _(
                "Ligne #{0} ({1}) : l'article a un modele de taxe, mais aucun ne s'applique a cette facture ({2}). "
                "La ligne partirait sans son modele, dans un autre groupe. Corrigez la categorie de taxe de la facture "
                "(et celle du client ou de l'adresse), ou l'onglet Taxe de l'article (DGI > Nettoyer les categories de "
                "taxe).").format(it.get("idx"), it.get("item_code"), "; ".join(reasons))))
    action = getattr(settings, "no_tax_invoice_action", None) or NO_TAX_BLOCK
    if action == NO_TAX_BLOCK and not doc.get("taxes_and_charges") and not (doc.get("taxes") or []):
        lines = [it for it in (doc.get("items") or [])
                 if not it.get("item_tax_template") and it.get("idx") not in flagged
                 and not _hors_champ(it.get("item_code"))]
        if lines:
            out.append(_hard("Facture sans taxe", _(
                "Facture sans aucune taxe : la ou les lignes #{0} partiraient dans le groupe par defaut {1} ({2}). "
                "Choisissez le modele de taxe d'article de la ligne ou un modele de taxes de vente sur la facture. "
                "Pour envoyer volontairement ces factures dans le groupe par defaut, reglez 'Facture sans aucune "
                "taxe' sur '{3}' dans DGI Compliance Settings.").format(
                ", #".join(str(it.get("idx")) for it in lines), settings.default_tax_group or "A",
                _group_label(settings.default_tax_group or "A"), NO_TAX_DEFAULT)))
    return out


def _group_label(code):
    from dgi_compliance.edef.seed import TAX_GROUPS_FACNO
    return (TAX_GROUPS_FACNO.get(code) or (code,))[0]

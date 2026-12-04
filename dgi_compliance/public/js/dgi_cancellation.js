// Manual cancellation of a normalization in progress (e-MCF or MCF) and relaunch on the other channel
// (dgi_compliance.fiscal.cancellation). Loaded on Sales Invoice, DGI Fiscal Operation and DGI Gateway Event
// (hooks.doctype_js).
window.dgi_cancel_normalization = window.dgi_cancel_normalization || function (invoice, channel, done) {
    const mcf = channel === "MCF";
    frappe.prompt([
        { fieldtype: "HTML", fieldname: "info", options: "<p>" + (mcf
            ? __("MCF : une facture encore en file est retiree aussitot. Si le poste MCF l'a deja prise, l'annulation est demandee : le poste verifie l'etat du MCF et annule la facture restee ouverte (38h C). Une facture deja normalisee le reste.")
            : __("e-MCF : la demande non confirmee est annulee (CANCEL). Si la confirmation est partie sans reponse et que l'e-MCF refuse l'annulation, rien ne change : verifiez le portail DGI.")) + "</p>" },
        { fieldtype: "Small Text", fieldname: "reason", label: __("Motif de l'annulation"), reqd: 1 },
    ], (v) => frappe.call({
        method: "dgi_compliance.fiscal.cancellation.cancel_normalization", args: { invoice, reason: v.reason },
        freeze: true, freeze_message: __("Annulation..."),
        callback: (r) => {
            const m = r.message || {};
            if (m.stage === "cancelled") {
                frappe.msgprint({ title: __("Normalisation annulee"), indicator: "green",
                    message: __("Preuve : {0}. La facture peut etre relancee (Normaliser, ou sur {1}).",
                        [frappe.utils.escape_html(m.proof || "-"), m.relaunch_on || "-"]) });
            } else if (m.message) {
                frappe.msgprint({ title: __("Annulation"), indicator: m.ok ? "blue" : "orange",
                    message: frappe.utils.escape_html(m.message) });
            }
            done && done();
        },
    }), __("Annuler la normalisation en cours"), __("Annuler la normalisation"));
};

window.dgi_relaunch_on_channel = window.dgi_relaunch_on_channel || function (operation, channel, done) {
    const target = channel === "MCF" ? "e-MCF" : "MCF";
    frappe.confirm(__("L'annulation prouve que la facture n'est pas normalisee sur {0}. La relancer sur {1} (canal impose, regle RENVOI_MANUEL) ?",
        [channel || "-", target]), () => frappe.call({
            method: "dgi_compliance.fiscal.cancellation.relaunch_on_channel", args: { operation },
            freeze: true, freeze_message: __("Relance..."),
            callback: (r) => {
                const m = r.message || {};
                if (m.ok && m.stage === "queued-mcf") {
                    frappe.show_alert({ message: __("Transmise au MCF (operation {0})", [m.operation || "?"]), indicator: "blue" }, 8);
                } else if (m.ok) {
                    frappe.show_alert({ message: __("Facture normalisee : {0}", [m.code_def || m.stage || ""]), indicator: "green" }, 8);
                } else if (m.message) {
                    frappe.msgprint({ title: __("Relance"), indicator: "red", message: frappe.utils.escape_html(m.message) });
                }
                done && done();
            },
        }));
};

// Journal of events: from the record of a manual cancellation, open the attempt and relaunch on the other channel.
frappe.ui.form.on("DGI Gateway Event", {
    refresh(frm) {
        if (frm.doc.fiscal_operation) {
            frm.add_custom_button(__("Ouvrir l'operation"), () =>
                frappe.set_route("Form", "DGI Fiscal Operation", frm.doc.fiscal_operation));
        }
        if (frm.doc.sales_invoice) {
            frm.add_custom_button(__("Ouvrir la facture"), () => frappe.set_route("Form", "Sales Invoice", frm.doc.sales_invoice));
        }
        if (frm.doc.event_code !== "ANNULATION_NORMALISATION" || !frm.doc.fiscal_operation) return;
        frappe.db.get_value("DGI Fiscal Operation", frm.doc.fiscal_operation,
            ["status", "error_code", "relaunched_operation", "channel"]).then((r) => {
            const op = (r && r.message) || {};
            if (op.relaunched_operation) {
                frm.dashboard.add_comment(__("Relancee sur l'autre canal : operation {0}.",
                    [frappe.utils.escape_html(op.relaunched_operation)]), "green", true);
            } else if (op.status === "Cancelled" && op.error_code === "ANNULATION_MANUELLE"
                    && frappe.user.has_role(["DGI Fiscal Manager", "System Manager"])) {
                const target = op.channel === "MCF" ? "e-MCF" : "MCF";
                frm.add_custom_button(__("Relancer sur {0}", [target]), () =>
                    dgi_relaunch_on_channel(frm.doc.fiscal_operation, op.channel, () => frm.reload_doc()));
            }
        });
    },
});

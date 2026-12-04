frappe.ui.form.on("DGI Fiscal Operation", {
    refresh(frm) {
        const colors = { Queued: "blue", Pending: "blue", Leased: "orange", Uncertain: "red", Checking: "orange", Normalized: "green",
                         Rejected: "red", Cancelled: "gray", Dispute: "red", Done: "green" };
        const waiting_cancel = frm.doc.cancel_requested && frm.doc.status !== "Cancelled";
        frm.page.set_indicator(waiting_cancel ? __("Annulation demandee") : __(frm.doc.status),
            waiting_cancel ? "orange" : (colors[frm.doc.status] || "gray"));
        // Manual cancellation of the normalization in progress, e-MCF or MCF (fiscal.cancellation)
        if (["Pending", "Queued", "Leased", "Uncertain", "Checking"].includes(frm.doc.status) && !frm.doc.cancel_requested
                && frm.doc.sales_invoice && frm.doc.op_type !== "RESYNC") {
            frm.add_custom_button(__("Annuler la normalisation"), () => dgi_cancel_normalization(frm.doc.sales_invoice,
                frm.doc.channel, () => frm.reload_doc()));
        }
        if (frm.doc.status === "Cancelled" && frm.doc.error_code === "ANNULATION_MANUELLE" && !frm.doc.relaunched_operation
                && frm.doc.sales_invoice && frappe.user.has_role(["DGI Fiscal Manager", "System Manager"])) {
            const target = frm.doc.channel === "MCF" ? "e-MCF" : "MCF";
            frm.add_custom_button(__("Relancer sur {0}", [target]), () => dgi_relaunch_on_channel(frm.doc.name,
                frm.doc.channel, () => frm.reload_doc()));
        }
        if (frm.doc.status === "Rejected" && frappe.user.has_role(["DGI Fiscal Manager", "System Manager"])) {
            const other = frm.doc.channel === "MCF" ? "e-MCF" : "MCF";
            frm.add_custom_button(__("Renvoyer sur l'autre canal ({0})", [other]), () => frappe.confirm(
                __("Le refus prouve que la facture n'a pas ete fiscalisee sur {0}. A utiliser seulement quand la cause tient a l'equipement, pas a la facture. Envoyer la facture sur {1} ?", [frm.doc.channel, other]),
                () => frappe.call({ method: "dgi_compliance.fiscal.registry.reroute_rejected", args: { operation: frm.doc.name },
                    freeze: true, callback: () => frm.reload_doc() })));
        }
        if (frm.doc.routing_explanation) {
            frm.dashboard.add_comment(frappe.utils.escape_html(frm.doc.routing_explanation), "blue", true);
        }
        if (frm.doc.status === "Dispute" && frappe.user.has_role(["DGI Fiscal Manager", "System Manager"])) {
            frm.add_custom_button(__("Clore le litige : NON normalisee"), () => {
                frappe.prompt({ fieldname: "justification", fieldtype: "Small Text", reqd: 1,
                                label: __("Justification (verification sur le portail DGI)") },
                    (v) => frappe.call({ method: "dgi_compliance.fiscal.api.resolve_dispute",
                        args: { operation: frm.doc.name, decision: "Rejected", justification: v.justification },
                        callback: () => frm.reload_doc() }),
                    __("Litige"), __("Confirmer"));
            });
        }
    },
});


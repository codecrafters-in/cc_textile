import { _t } from "@web/core/l10n/translation";
import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";


export class TextileDeliverySummaryField extends Component {
    static template = "cc_textile_set_builder.TextileDeliverySummaryField";
    static props = {
        ...standardFieldProps,
    };

    get value() {
        return this.props.record.data[this.props.name] || {};
    }

    get rows() {
        return this.value.rows || [];
    }

    get hasRows() {
        return Boolean(this.rows.length);
    }

    get emptyMessage() {
        return this.value.empty_message || _t("No customer-facing products to show.");
    }

    statusClass(row) {
        if (row.status === "Done" || row.status === "Ready") {
            return "text-success";
        }
        if (row.status === "Partial") {
            return "text-warning";
        }
        return "text-muted";
    }
}

export const textileDeliverySummaryField = {
    component: TextileDeliverySummaryField,
    displayName: _t("Textile Delivery Summary"),
    supportedTypes: ["json"],
};

registry.category("fields").add("cc_textile_delivery_summary", textileDeliverySummaryField);

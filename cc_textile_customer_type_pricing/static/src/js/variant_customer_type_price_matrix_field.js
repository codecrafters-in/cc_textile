import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { Component, useState } from "@odoo/owl";
import { useRecordObserver } from "@web/model/relational_model/utils";


export class VariantCustomerTypePriceMatrixField extends Component {
    static template = "cc_textile_customer_type_pricing.VariantCustomerTypePriceMatrixField";
    static props = {
        ...standardFieldProps,
    };

    setup() {
        this.state = useState({
            matrix: this._clone(this.value),
        });
        useRecordObserver((record) => {
            this.state.matrix = this._clone(record.data[this.props.name]);
        });
    }

    get value() {
        return this.props.record.data[this.props.name] || {};
    }

    get columns() {
        return this.state.matrix.columns || [];
    }

    get rows() {
        return this.state.matrix.rows || [];
    }

    get hasMatrix() {
        return this.columns.length && this.rows.length;
    }

    get emptyMessage() {
        return this.state.matrix.empty_message || _t("No variant customer type prices to show.");
    }

    get rowHeaderLabel() {
        return this.state.matrix.row_header_label || _t("Product Variant");
    }

    rowKey(row) {
        return row.option_id || row.product_id;
    }

    _clone(value) {
        return JSON.parse(JSON.stringify(value || {}));
    }

    cell(row, column) {
        return (row.cells || {})[String(column.customer_type_id)] || {};
    }

    isChanged(cell) {
        return (cell.price_input || "") !== (cell.initial_price_input || "");
    }

    statusClass(cell) {
        if (cell.status_key === "missing_pricelist") {
            return "text-danger";
        }
        if (["variant_price", "product_price", "pricelist_rule"].includes(cell.status_key)) {
            return "text-success";
        }
        return "text-muted";
    }

    onPriceInput(row, column, ev) {
        if (this.props.readonly) {
            return;
        }
        const matrix = this._clone(this.state.matrix);
        const matrixRow = matrix.rows.find((candidate) => candidate.product_id === row.product_id);
        if (!matrixRow) {
            return;
        }
        const key = String(column.customer_type_id);
        matrixRow.cells = matrixRow.cells || {};
        matrixRow.cells[key] = matrixRow.cells[key] || {};
        matrixRow.cells[key].price_input = ev.target.value;
        this.state.matrix = matrix;
        this.props.record.update({ [this.props.name]: matrix });
    }
}

export const variantCustomerTypePriceMatrixField = {
    component: VariantCustomerTypePriceMatrixField,
    displayName: _t("Variant Customer Type Price Matrix"),
    supportedTypes: ["json"],
};

registry.category("fields").add(
    "cc_textile_variant_customer_type_price_matrix",
    variantCustomerTypePriceMatrixField
);

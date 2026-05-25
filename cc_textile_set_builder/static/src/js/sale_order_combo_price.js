import { ProductLabelSectionAndNoteListRender } from '@account/components/product_label_section_and_note_field/product_label_section_and_note_field_o2m';
import { SaleOrderLineListRenderer } from '@sale/js/sale_order_line_field/sale_order_line_field';
import { patch } from '@web/core/utils/patch';

patch(SaleOrderLineListRenderer.prototype, {
    isCellReadonly(column, record) {
        const readonly = ProductLabelSectionAndNoteListRender.prototype.isCellReadonly.call(
            this,
            column,
            record
        );
        const allowedComboItemFields = ['name', 'tax_ids', 'qty_delivered'];
        if (
            record.data.cc_textile_editable_combo_item_price
            && column.name === 'price_unit'
        ) {
            allowedComboItemFields.push('price_unit');
        }
        return readonly || (
            this.isComboItem(record)
            && !allowedComboItemFields.includes(column.name)
        );
    },
});

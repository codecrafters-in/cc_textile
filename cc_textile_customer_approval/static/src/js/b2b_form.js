import { Interaction } from '@web/public/interaction';
import { registry } from '@web/core/registry';

/**
 * Toggles the conditional B2B fields on the customer approval form:
 *  - the GST Number (core ``vat``) field shows only when "GST available" = Yes;
 *  - the "Other requirement" field shows only when Interested Product = Other.
 *
 * Runs only where the radios/select exist (the /my/account B2B form), so it is a
 * no-op on the regular checkout address forms that share the same selector.
 */
export class CCTextileB2BForm extends Interaction {
    static selector = '.o_customer_address_fill';
    dynamicContent = {
        'input[name="cc_textile_gst_available"]': { 't-on-change': this.toggleGst },
        'select[name="cc_textile_interested_product"]': { 't-on-change': this.toggleOther },
    };

    setup() {
        this.form = this.el.querySelector('form.address_autoformat');
    }

    start() {
        this.relocateGst();
        this.lockIfUnderReview();
        this.toggleGst();
        this.toggleOther();
    }

    relocateGst() {
        if (!this.form) {
            return;
        }
        const gstDiv = this.form.querySelector('#cc_textile_div_gst_available');
        const vatDiv = this.form.querySelector('#div_vat');
        if (gstDiv && vatDiv) {
            // Render the GST Number input directly below the "GST available?" choice
            // instead of up in the standard address block.
            gstDiv.insertAdjacentElement('afterend', vatDiv);
        }
    }

    lockIfUnderReview() {
        if (!this.form) {
            return;
        }
        // The server disables the submit button while the account is awaiting
        // review or blocked; mirror that by making every input read-only so the
        // customer cannot edit details until the account is approved.
        const submitBtn = this.form.querySelector('#save_address');
        if (!submitBtn || !submitBtn.disabled) {
            return;
        }
        this.form.querySelectorAll('input, select, textarea').forEach((field) => {
            field.disabled = true;
        });
    }

    toggleGst() {
        if (!this.form) {
            return;
        }
        const yes = this.form.querySelector('input[name="cc_textile_gst_available"][value="yes"]');
        const vatDiv = this.form.querySelector('#div_vat');
        if (!yes || !vatDiv) {
            return;
        }
        vatDiv.classList.toggle('d-none', !yes.checked);
    }

    toggleOther() {
        if (!this.form) {
            return;
        }
        const select = this.form.querySelector('select[name="cc_textile_interested_product"]');
        const otherDiv = this.form.querySelector('#cc_textile_div_interested_product_other');
        if (!select || !otherDiv) {
            return;
        }
        otherDiv.classList.toggle('d-none', select.value !== 'other');
    }
}

registry
    .category('public.interactions')
    .add('cc_textile_customer_approval.b2b_form', CCTextileB2BForm);

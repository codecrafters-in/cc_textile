import { patch } from '@web/core/utils/patch';
import { WebsiteSale } from '@website_sale/interactions/website_sale';

const SUMMARY_SELECTOR = '.cc_textile_bundle_summary';
const BASE_QTY_SELECTOR = '[data-cc-bundle-base-qty]';

function formatQty(value) {
    return String(Math.round(value * 100) / 100);
}

function getQuantityInput(summary) {
    const container = summary.closest('#product_detail') || summary.closest('form') || document;
    return container.querySelector('input[name="add_qty"], input[name="quantity"]');
}

function updateSummary(summary) {
    const input = getQuantityInput(summary);
    const mainQty = Math.max(Number(input?.value) || 1, 1);
    summary.querySelectorAll(BASE_QTY_SELECTOR).forEach((element) => {
        const baseQty = Number(element.dataset.ccBundleBaseQty) || 0;
        element.textContent = formatQty(baseQty * mainQty);
    });
    summary.classList.toggle('cc_textile_bundle_multiplied', mainQty > 1);
}

function initSummary(summary) {
    if (summary.__ccTextileBundleMatrixInitialized) {
        return;
    }
    summary.__ccTextileBundleMatrixInitialized = true;
    const input = getQuantityInput(summary);
    if (input) {
        ['change', 'input'].forEach((eventName) =>
            input.addEventListener(eventName, () => updateSummary(summary))
        );
    }
    updateSummary(summary);
}

const UNIT_PRICE_SELECTOR = '.cc_textile_bundle_unit_price';

/**
 * Keep the headline per-piece price in step with the pack total.
 *
 * website_sale rewrites `.oe_price` whenever the combination changes (a
 * quantity break on the customer's pricelist, for instance), so the per-piece
 * figure printed server-side has to follow. Same source (`combination.price`)
 * and same formatter as the total, so the two can never disagree. The count in
 * `data-cc-set-count` is the bundle's member sets, which the shop calls pcs.
 */
function updateUnitPrice(parent, combination, precision) {
    const unitPrice = parent.querySelector(UNIT_PRICE_SELECTOR);
    const value = unitPrice?.querySelector('.oe_currency_value');
    const setCount = Number(unitPrice?.dataset.ccSetCount) || 0;
    if (!value || setCount <= 0 || typeof combination.price !== 'number') {
        return;
    }
    value.textContent = this._priceToStr(combination.price / setCount, precision);
}

patch(WebsiteSale.prototype, {
    start() {
        super.start(...arguments);
        this.el.querySelectorAll(SUMMARY_SELECTOR).forEach(initSummary);
    },

    _onChangeCombination(ev, parent, combination) {
        super._onChangeCombination(...arguments);
        updateUnitPrice.call(this, parent, combination, combination.currency_precision);
    },
});

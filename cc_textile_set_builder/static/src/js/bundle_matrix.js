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

patch(WebsiteSale.prototype, {
    start() {
        super.start(...arguments);
        this.el.querySelectorAll(SUMMARY_SELECTOR).forEach(initSummary);
    },
});

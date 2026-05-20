import { _t } from '@web/core/l10n/translation';
import { patch } from '@web/core/utils/patch';
import { patchDynamicContent } from '@web/public/utils';
import { CartLine } from '@website_sale/interactions/cart_line';
import { WebsiteSale } from '@website_sale/interactions/website_sale';
import wSaleUtils from '@website_sale/js/website_sale_utils';

const WARNING_CLASS = 'cc_max_saleable_quantity_warning';

function getMaxQuantity(input) {
    const maxQuantity = Number.parseFloat(input?.dataset.max);
    return Number.isFinite(maxQuantity) ? maxQuantity : null;
}

function getWarningMessage(maxQuantity) {
    return _t("Maximum saleable quantity is %s right now.", String(maxQuantity));
}

function getQuantityInputFromProductPage(target) {
    return target.closest('.input-group')?.querySelector('input[name="add_qty"]');
}

function isPlusButton(button) {
    return !button?.querySelector('i')?.classList.contains('oi-minus')
        && button?.name !== 'remove_one';
}

function isAtMax(input) {
    const maxQuantity = getMaxQuantity(input);
    if (maxQuantity === null) {
        return false;
    }
    return Number.parseFloat(input.value || 0) >= maxQuantity;
}

function clampInputToMax(input) {
    const maxQuantity = getMaxQuantity(input);
    const requestedQuantity = Number.parseFloat(input?.value || 0);
    if (maxQuantity === null || !Number.isFinite(requestedQuantity) || requestedQuantity <= maxQuantity) {
        return;
    }
    input.value = String(maxQuantity);
    showMaxQuantityWarning(input);
}

function getMessageContainer(input) {
    const cartLine = input?.closest('.o_cart_product');
    if (cartLine) {
        let container = cartLine.querySelector('.cc_cart_max_saleable_quantity_messages');
        if (!container) {
            container = document.createElement('div');
            container.className = 'cc_cart_max_saleable_quantity_messages w-100';
            const details = cartLine.querySelector('.d-flex.flex-column.flex-grow-1');
            (details || cartLine).append(container);
        }
        return container;
    }
    const scope = input?.closest('.js_product, .o_cart_product, #product_detail, form');
    return scope?.querySelector('.availability_messages');
}

function clearMaxQuantityWarning(input) {
    getMessageContainer(input)?.querySelector(`.${WARNING_CLASS}`)?.remove();
}

function showMaxQuantityWarning(input) {
    const maxQuantity = getMaxQuantity(input);
    if (maxQuantity === null) {
        return;
    }
    const message = getWarningMessage(maxQuantity);
    const container = getMessageContainer(input);
    if (!container) {
        wSaleUtils.showWarning(message);
        return;
    }
    let warning = container.querySelector(`.${WARNING_CLASS}`);
    if (!warning) {
        warning = document.createElement('div');
        warning.className = `${WARNING_CLASS} alert alert-warning my-2 mb-0`;
        warning.setAttribute('role', 'alert');
        container.append(warning);
    }
    warning.textContent = message;
}

patch(WebsiteSale.prototype, {
    setup() {
        super.setup();
        patchDynamicContent(this.dynamicContent, {
            '.js_main_product input[name="add_qty"]': {
                't-on-keydown': this.onKeydownAddQuantity.bind(this),
            },
        });
    },

    onKeydownAddQuantity(ev) {
        if (ev.key !== 'Enter') {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        clampInputToMax(ev.currentTarget);
        ev.currentTarget.dispatchEvent(new Event('change', { bubbles: true }));
    },

    onChangeAddQuantity(ev) {
        clampInputToMax(ev.currentTarget);
        return super.onChangeAddQuantity(...arguments);
    },

    onChangeQuantity(ev) {
        const input = getQuantityInputFromProductPage(ev.currentTarget);
        if (input && isPlusButton(ev.currentTarget) && isAtMax(input)) {
            showMaxQuantityWarning(input);
            return;
        }
        clearMaxQuantityWarning(input);
        return super.onChangeQuantity(...arguments);
    },
});

patch(CartLine.prototype, {
    async incOrDecQuantity(ev, currentTargetEl) {
        const input = currentTargetEl.closest('.css_quantity')?.querySelector('input.js_quantity');
        if (input && isPlusButton(currentTargetEl) && isAtMax(input)) {
            showMaxQuantityWarning(input);
            return;
        }
        clearMaxQuantityWarning(input);
        return super.incOrDecQuantity(...arguments);
    },
});

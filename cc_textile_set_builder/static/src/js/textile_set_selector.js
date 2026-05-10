import { patch } from '@web/core/utils/patch';
import { CartService } from '@website_sale/js/cart_service';
import { WebsiteSale } from '@website_sale/interactions/website_sale';

const SELECTOR = '.cc_textile_set_selector';
const VALUE_INPUT_SELECTOR = '.cc_textile_set_value_input';

function getSelectorData(selector) {
    if (!selector.__ccTextileSetData) {
        try {
            selector.__ccTextileSetData = JSON.parse(selector.dataset.ccTextileSetData || '{}');
        } catch {
            selector.__ccTextileSetData = {};
        }
    }
    return selector.__ccTextileSetData;
}

function getSelectedValues(selector) {
    const selected = {};
    selector.querySelectorAll(`${VALUE_INPUT_SELECTOR}:checked`).forEach((input) => {
        selected[String(input.dataset.attributeId)] = Number(input.value);
    });
    return selected;
}

function optionMatchesSelection(option, attributes, selected, exact = false) {
    for (const attribute of attributes) {
        const attributeId = String(attribute.id);
        const selectedValue = selected[attributeId];
        if (!selectedValue) {
            if (exact) {
                return false;
            }
            continue;
        }
        if (String(option.key?.[attributeId]) !== String(selectedValue)) {
            return false;
        }
    }
    return true;
}

function findExactOption(data, selected) {
    const attributes = data.attributes || [];
    if (!attributes.length) {
        return (data.options || [])[0];
    }
    return (data.options || []).find((option) => optionMatchesSelection(option, attributes, selected, true));
}

function valueIsAvailable(data, selected, attributeId, valueId) {
    const candidate = { ...selected, [String(attributeId)]: Number(valueId) };
    return (data.options || []).some((option) => (
        optionMatchesSelection(option, data.attributes || [], candidate)
    ));
}

function setHiddenValue(selector, name, value) {
    const input = selector.querySelector(`input[name="${name}"]`);
    if (input) {
        input.value = value || '';
    }
}

function updateButtons(selector, enabled) {
    const container = selector.closest('#product_detail') || selector.closest('form') || document;
    container.querySelectorAll('#add_to_cart, .o_we_buy_now').forEach((button) => {
        button.classList.toggle('disabled', !enabled);
        button.toggleAttribute('disabled', !enabled);
        button.setAttribute('aria-disabled', enabled ? 'false' : 'true');
    });
}

function setMessage(selector, message) {
    const messageElement = selector.querySelector('.cc_textile_set_message');
    if (messageElement) {
        messageElement.textContent = message || '';
    }
}

function clearInvalidSelections(selector, changedAttributeId) {
    if (!changedAttributeId) {
        return;
    }
    const data = getSelectorData(selector);
    let selected = getSelectedValues(selector);
    selector.querySelectorAll(`${VALUE_INPUT_SELECTOR}:checked`).forEach((input) => {
        const attributeId = String(input.dataset.attributeId);
        if (attributeId === String(changedAttributeId)) {
            return;
        }
        if (!valueIsAvailable(data, selected, attributeId, input.value)) {
            input.checked = false;
            selected = getSelectedValues(selector);
        }
    });
}

function refreshSelector(selector, changedAttributeId = false) {
    const data = getSelectorData(selector);
    const attributes = data.attributes || [];
    const options = data.options || [];

    if (!options.length) {
        updateButtons(selector, false);
        setMessage(selector, 'No available set option is configured.');
        return;
    }

    clearInvalidSelections(selector, changedAttributeId);
    const selected = getSelectedValues(selector);

    selector.querySelectorAll(VALUE_INPUT_SELECTOR).forEach((input) => {
        const attributeId = input.dataset.attributeId;
        const valueId = input.value;
        const available = valueIsAvailable(data, selected, attributeId, valueId);
        input.disabled = !available;
        if (!available && input.checked) {
            input.checked = false;
        }
        const pill = input.closest('.cc_textile_set_value');
        if (pill) {
            pill.classList.toggle('active', input.checked);
            pill.classList.toggle('css_not_available', !available);
            pill.classList.toggle('disabled', !available);
        }
    });

    const exactOption = findExactOption(data, getSelectedValues(selector));
    setHiddenValue(selector, 'cc_textile_set_combo_item_id', exactOption?.combo_item_id);
    setHiddenValue(selector, 'cc_textile_set_option_product_id', exactOption?.product_id);
    setHiddenValue(selector, 'cc_textile_set_option_product_tmpl_id', exactOption?.product_tmpl_id);
    updateButtons(selector, Boolean(exactOption));
    setMessage(selector, exactOption ? '' : 'Select an available set option.');

    if (!attributes.length && exactOption) {
        updateButtons(selector, true);
    }
}

function preselectSingleOption(selector) {
    const data = getSelectorData(selector);
    if ((data.options || []).length !== 1) {
        return;
    }
    const option = data.options[0];
    for (const [attributeId, valueId] of Object.entries(option.key || {})) {
        const input = selector.querySelector(
            `${VALUE_INPUT_SELECTOR}[data-attribute-id="${attributeId}"][value="${valueId}"]`
        );
        if (input) {
            input.checked = true;
        }
    }
}

function initSelector(selector) {
    if (selector.__ccTextileSetInitialized) {
        return;
    }
    selector.__ccTextileSetInitialized = true;
    preselectSingleOption(selector);
    selector.querySelectorAll('.cc_textile_set_value').forEach((pill) => {
        pill.addEventListener('click', () => {
            const input = pill.querySelector(VALUE_INPUT_SELECTOR);
            if (!input || input.disabled || input.checked) {
                return;
            }
            input.checked = true;
            input.dispatchEvent(new Event('change', { bubbles: true }));
        });
    });
    selector.querySelectorAll(VALUE_INPUT_SELECTOR).forEach((input) => {
        input.addEventListener('change', () => refreshSelector(selector, input.dataset.attributeId));
    });
    refreshSelector(selector);
}

patch(WebsiteSale.prototype, {
    start() {
        super.start(...arguments);
        this.el.querySelectorAll(SELECTOR).forEach(initSelector);
    },

    _updateRootProduct(form) {
        super._updateRootProduct(...arguments);
        const selector = form.querySelector(SELECTOR);
        if (!selector) {
            return;
        }
        const comboItemId = Number(selector.querySelector('input[name="cc_textile_set_combo_item_id"]')?.value);
        const optionProductId = Number(selector.querySelector('input[name="cc_textile_set_option_product_id"]')?.value);
        const optionProductTemplateId = Number(
            selector.querySelector('input[name="cc_textile_set_option_product_tmpl_id"]')?.value
        );
        Object.assign(this.rootProduct, {
            ccTextileSet: true,
            ccTextileSetComboItemId: comboItemId || false,
            ccTextileSetOptionProductId: optionProductId || false,
            ccTextileSetOptionProductTemplateId: optionProductTemplateId || false,
        });
    },
});

patch(CartService.prototype, {
    async add(product, options = {}) {
        if (!product.ccTextileSet) {
            return super.add(...arguments);
        }
        if (
            !product.ccTextileSetComboItemId ||
            !product.ccTextileSetOptionProductId ||
            !product.ccTextileSetOptionProductTemplateId
        ) {
            return 0;
        }
        const quantity = product.quantity || 1;
        return this._makeRequest({
            productTemplateId: product.productTemplateId,
            productId: product.productId,
            quantity,
            linked_products: [
                {
                    product_id: product.ccTextileSetOptionProductId,
                    product_template_id: product.ccTextileSetOptionProductTemplateId,
                    parent_product_template_id: product.productTemplateId,
                    quantity,
                    combo_item_id: product.ccTextileSetComboItemId,
                    no_variant_attribute_value_ids: [],
                    product_custom_attribute_values: [],
                },
            ],
            shouldRedirectToCart: Boolean(options.isBuyNow && (options.redirectToCart ?? true)),
        });
    },
});

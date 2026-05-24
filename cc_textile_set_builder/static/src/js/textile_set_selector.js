import { patch } from '@web/core/utils/patch';
import { localization } from '@web/core/l10n/localization';
import { insertThousandsSep } from '@web/core/utils/numbers';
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

function optionIsAvailable(option) {
    return Boolean(option?.is_available);
}

function valueIsAvailable(data, selected, attributeId, valueId) {
    const candidate = { ...selected, [String(attributeId)]: Number(valueId) };
    return (data.options || []).some((option) => (
        optionIsAvailable(option) && optionMatchesSelection(option, data.attributes || [], candidate)
    ));
}

function setHiddenValue(selector, name, value) {
    const input = selector.querySelector(`input[name="${name}"]`);
    if (input) {
        input.value = value || '';
    }
}

function isReadyForCart(selector) {
    return Boolean(
        selector.querySelector('input[name="cc_textile_set_combo_item_id"]')?.value &&
        selector.querySelector('input[name="cc_textile_set_option_product_id"]')?.value &&
        selector.querySelector('input[name="cc_textile_set_option_product_tmpl_id"]')?.value
    );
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

function getProductContainer(selector) {
    return selector.closest('#product_detail') || selector.closest('form') || document;
}

function getPriceElement(selector) {
    return getProductContainer(selector).querySelector('.oe_price .oe_currency_value');
}

function getPricePrecision(selector) {
    const productPrice = getProductContainer(selector).querySelector('.product_price');
    const precision = Number.parseInt(productPrice?.dataset.precision, 10);
    return Number.isInteger(precision) ? precision : 2;
}

function parsePrice(text) {
    const { thousandsSep, decimalPoint } = localization;
    let value = String(text || '').replace(/[^0-9+\-.,]/g, '');
    if (thousandsSep) {
        value = value.split(thousandsSep).join('');
    }
    if (decimalPoint && decimalPoint !== '.') {
        value = value.replace(decimalPoint, '.');
    }
    return Number(value) || 0;
}

function formatPrice(price, precision) {
    const formatted = Number(price || 0).toFixed(precision).split('.');
    const { thousandsSep, decimalPoint, grouping } = localization;
    formatted[0] = insertThousandsSep(formatted[0], thousandsSep, grouping);
    return formatted.join(decimalPoint);
}

function captureBasePrice(selector, force = false) {
    if (!force && selector.__ccTextileSetBasePrice !== undefined) {
        return;
    }
    const priceElement = getPriceElement(selector);
    if (priceElement) {
        selector.__ccTextileSetBasePrice = parsePrice(priceElement.textContent);
    }
}

function updateDisplayedPrice(selector, option) {
    captureBasePrice(selector);
    const priceElement = getPriceElement(selector);
    if (!priceElement || selector.__ccTextileSetBasePrice === undefined) {
        return;
    }
    if (optionIsAvailable(option) && Number.isFinite(Number(option.final_price))) {
        priceElement.textContent = formatPrice(
            Number(option.final_price || 0),
            getPricePrecision(selector)
        );
        return;
    }
    const extraPrice = optionIsAvailable(option) ? Number(option.extra_price || 0) : 0;
    priceElement.textContent = formatPrice(
        selector.__ccTextileSetBasePrice + extraPrice,
        getPricePrecision(selector)
    );
}

function getQuantityInput(selector) {
    return getProductContainer(selector).querySelector('input[name="add_qty"], input[name="quantity"]');
}

function findSelectorFromElement(element) {
    const container = element?.closest?.('#product_detail') || element?.closest?.('form');
    return container?.querySelector(SELECTOR) || null;
}

function formatQty(qty) {
    const number = Number(qty || 0);
    return Number.isInteger(number) ? String(number) : String(number);
}

function updateQuantityLimit(selector, option, preferredQty = null, notify = true) {
    const quantityInput = getQuantityInput(selector);
    if (!quantityInput) {
        return;
    }
    if (!optionIsAvailable(option)) {
        quantityInput.removeAttribute('max');
        delete quantityInput.dataset.max;
        return;
    }
    const availableQty = Number(option.available_qty || 0);
    const minQty = Number(quantityInput.dataset.min || 1);
    const currentQty = Number(quantityInput.value || minQty);
    const requestedQty = preferredQty === null ? currentQty : Number(preferredQty || minQty);
    const nextQty = Math.max(minQty, Math.min(requestedQty, availableQty));
    quantityInput.max = String(availableQty);
    quantityInput.dataset.max = String(availableQty);
    if (currentQty !== nextQty) {
        quantityInput.value = String(nextQty);
    }
    if (notify && currentQty !== nextQty) {
        quantityInput.dispatchEvent(new Event('change', { bubbles: true }));
    }
}

function updateSelectedOptionQuantityLimit(selector, preferredQty = null, notify = true) {
    const exactOption = findExactOption(getSelectorData(selector), getSelectedValues(selector));
    updateQuantityLimit(selector, exactOption, preferredQty, notify);
}

function getAvailabilityMessage(option) {
    if (!option) {
        return 'Select an available set option.';
    }
    if (!optionIsAvailable(option)) {
        return `${option.name} is not available.`;
    }
    const qty = formatQty(option.available_qty);
    return `${qty} ${Number(option.available_qty) === 1 ? 'set' : 'sets'} available.`;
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
    const canSellExactOption = optionIsAvailable(exactOption);
    setHiddenValue(selector, 'cc_textile_set_combo_item_id', canSellExactOption && exactOption.combo_item_id);
    setHiddenValue(selector, 'cc_textile_set_option_product_id', canSellExactOption && exactOption.product_id);
    setHiddenValue(selector, 'cc_textile_set_option_product_tmpl_id', canSellExactOption && exactOption.product_tmpl_id);
    setHiddenValue(selector, 'cc_textile_set_option_available_qty', canSellExactOption && exactOption.available_qty);
    updateButtons(selector, canSellExactOption);
    updateQuantityLimit(selector, exactOption);
    updateDisplayedPrice(selector, exactOption);
    setMessage(selector, getAvailabilityMessage(exactOption));

    if (!attributes.length && canSellExactOption) {
        updateButtons(selector, true);
    }
}

function preselectSingleOption(selector) {
    const data = getSelectorData(selector);
    if ((data.options || []).length !== 1) {
        return;
    }
    const option = data.options[0];
    if (!optionIsAvailable(option)) {
        return;
    }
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
    captureBasePrice(selector, true);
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

    async onClickAdd(ev) {
        const selector = findSelectorFromElement(ev.currentTarget);
        if (selector) {
            refreshSelector(selector);
            if (!isReadyForCart(selector)) {
                ev.preventDefault();
                updateButtons(selector, false);
                setMessage(selector, 'Select an available set option.');
                return 0;
            }
        }
        return super.onClickAdd(...arguments);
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
        const optionAvailableQty = Number(
            selector.querySelector('input[name="cc_textile_set_option_available_qty"]')?.value
        );
        Object.assign(this.rootProduct, {
            ccTextileSet: true,
            ccTextileSetComboItemId: comboItemId || false,
            ccTextileSetOptionProductId: optionProductId || false,
            ccTextileSetOptionProductTemplateId: optionProductTemplateId || false,
            ccTextileSetOptionAvailableQty: optionAvailableQty || 0,
        });
    },

    onChangeQuantity(ev) {
        const selector = findSelectorFromElement(ev.currentTarget);
        if (selector) {
            updateSelectedOptionQuantityLimit(selector, null, false);
        }
        const result = super.onChangeQuantity(...arguments);
        if (selector) {
            const quantityInput = getQuantityInput(selector);
            updateSelectedOptionQuantityLimit(selector, Number(quantityInput?.value || 1), false);
        }
        return result;
    },

    async _onChangeCombinationStock(ev, parent, combination) {
        const selector = findSelectorFromElement(parent);
        const quantityInput = selector && getQuantityInput(selector);
        const preferredQty = Number(quantityInput?.value || 1);
        const result = await super._onChangeCombinationStock(...arguments);
        if (selector) {
            captureBasePrice(selector, true);
            refreshSelector(selector);
            updateSelectedOptionQuantityLimit(selector, preferredQty, false);
        }
        return result;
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

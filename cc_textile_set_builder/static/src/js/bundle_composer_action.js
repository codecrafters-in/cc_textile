import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

let uidCounter = 1;
const nextId = () => uidCounter++;

export class CcTextileBundleComposer extends Component {
    static template = "cc_textile_set_builder.BundleComposer";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.searchTimers = {};
        this.defaultRoles = ["Kurti", "Bottom", "Dupatta"];

        this.state = useState({
            loading: true,
            saving: false,
            colourAttribute: false,
            sizeAttribute: false,
            currencySymbol: "",
            customerTypes: [],
            bundle: {
                name: "",
                price: 0,
                price_overridden: false,
                ct_prices: {},
                ct_overridden: {},
                category_id: false,
                public_categ_ids: [],
                publish: false,
            },
            sets: [],
        });

        onWillStart(async () => {
            const data = await this.orm.call("cc.textile.bundle.composer", "composer_load", []);
            this.state.colourAttribute = data.colour_attribute || false;
            this.state.sizeAttribute = data.size_attribute || false;
            this.defaultRoles = data.default_roles && data.default_roles.length
                ? data.default_roles
                : this.defaultRoles;
            this.state.bundle.category_id = data.bundle_category ? data.bundle_category.id : false;
            this.state.bundle.public_categ_ids = data.public_categ_ids || [];
            this.state.currencySymbol = data.currency_symbol || "";
            this.state.customerTypes = data.customer_types || [];
            this.addSet();
            this.recomputeTotals();
            this.state.loading = false;
        });
    }

    // ── blank rows ─────────────────────────────────────────────────────
    blankComponent(role) {
        return {
            key: nextId(),
            role_name: role || "",
            garment_id: false,
            garment_name: "",
            garment_results: [],
            garment_open: false,
            searching: false,
            colour_id: false,
            colour_name: "",
            colour_open: false,
            size_id: false,
            size_name: "",
            size_open: false,
            price: 0,
            ct_prices: {},
            ct_overridden: {},
            quantity: 1,
            on_hand_qty: "",
            resolved: null,
        };
    }

    blankSet() {
        return {
            key: nextId(),
            mode: "new",
            collapsed: false,
            quantity: 1,
            existing_set: null,
            existing_query: "",
            existing_results: [],
            existing_searching: false,
            name: "",
            price: 0,
            price_overridden: false,
            ct_prices: {},
            ct_overridden: {},
            components: this.defaultRoles.map((role) => this.blankComponent(role)),
        };
    }

    addSet() {
        this.state.sets.push(this.blankSet());
        this.recomputeTotals();
    }
    removeSet(setBlock) {
        const idx = this.state.sets.indexOf(setBlock);
        if (idx >= 0) {
            this.state.sets.splice(idx, 1);
        }
        this.recomputeTotals();
    }
    setMode(setBlock, mode) {
        setBlock.mode = mode;
        this.recomputeTotals();
    }
    toggleCollapse(setBlock) {
        setBlock.collapsed = !setBlock.collapsed;
    }
    addComponent(setBlock) {
        setBlock.components.push(this.blankComponent(""));
        this.recomputeTotals();
    }
    removeComponent(setBlock, component) {
        const idx = setBlock.components.indexOf(component);
        if (idx >= 0) {
            setBlock.components.splice(idx, 1);
        }
        this.recomputeTotals();
    }

    debounce(key, fn, delay = 220) {
        clearTimeout(this.searchTimers[key]);
        this.searchTimers[key] = setTimeout(fn, delay);
    }

    // ── existing set picker ────────────────────────────────────────────
    onExistingQuery(setBlock, ev) {
        setBlock.existing_query = ev.target.value;
        setBlock.existing_set = null;
        const query = setBlock.existing_query;
        this.debounce("set-" + setBlock.key, async () => {
            setBlock.existing_searching = true;
            setBlock.existing_results = await this.orm.call(
                "cc.textile.bundle.composer", "composer_search_sets", [query]
            );
            setBlock.existing_searching = false;
        });
    }
    pickExistingSet(setBlock, result) {
        setBlock.existing_set = result;
        setBlock.existing_query = result.name;
        setBlock.existing_results = [];
        this.recomputeTotals();
    }
    clearExistingSet(setBlock) {
        setBlock.existing_set = null;
        setBlock.existing_query = "";
        setBlock.existing_results = [];
        this.recomputeTotals();
    }

    // ── garment picker (existing OR create-by-name) ────────────────────
    onGarmentInput(component, ev) {
        component.garment_name = ev.target.value;
        component.garment_id = false;
        component.garment_open = true;
        const query = component.garment_name;
        this.debounce("garment-" + component.key, async () => {
            component.searching = true;
            const results = await this.orm.call(
                "cc.textile.bundle.composer", "composer_search_garments", [query]
            );
            component.garment_results = results;
            component.searching = false;
            // Auto-link when the typed name exactly matches an existing garment.
            const exact = results.find(
                (g) => g.name.toLowerCase() === (query || "").trim().toLowerCase()
            );
            if (exact) {
                component.garment_id = exact.id;
            }
            this.resolveComponent(component);
        });
    }
    pickGarment(component, garment) {
        component.garment_id = garment.id;
        component.garment_name = garment.name;
        component.garment_results = [];
        component.garment_open = false;
        if (!component.price) {
            component.price = garment.list_price || 0;
        }
        this.recomputeTotals();
        this.resolveComponent(component);
    }
    closeGarment(component) {
        setTimeout(() => (component.garment_open = false), 200);
    }

    // ── colour / size pickers (existing values OR create-by-name) ──────
    valuesFor(attribute, typed) {
        if (!attribute) {
            return [];
        }
        const text = (typed || "").trim().toLowerCase();
        if (!text) {
            return attribute.values;
        }
        return attribute.values.filter((v) => v.name.toLowerCase().includes(text));
    }
    matchValueId(attribute, name) {
        if (!attribute) {
            return false;
        }
        const text = (name || "").trim().toLowerCase();
        const match = attribute.values.find((v) => v.name.toLowerCase() === text);
        return match ? match.id : false;
    }

    onColourInput(component, ev) {
        component.colour_name = ev.target.value;
        component.colour_id = this.matchValueId(this.state.colourAttribute, component.colour_name);
        component.colour_open = true;
        this.resolveComponent(component);
    }
    pickColour(component, value) {
        component.colour_id = value.id;
        component.colour_name = value.name;
        component.colour_open = false;
        this.resolveComponent(component);
    }
    closeColour(component) {
        setTimeout(() => (component.colour_open = false), 200);
    }

    onSizeInput(component, ev) {
        component.size_name = ev.target.value;
        component.size_id = this.matchValueId(this.state.sizeAttribute, component.size_name);
        component.size_open = true;
        this.resolveComponent(component);
    }
    pickSize(component, value) {
        component.size_id = value.id;
        component.size_name = value.name;
        component.size_open = false;
        this.resolveComponent(component);
    }
    closeSize(component) {
        setTimeout(() => (component.size_open = false), 200);
    }

    resolveComponent(component) {
        if (!(component.garment_name || "").trim()) {
            component.resolved = null;
            return;
        }
        this.debounce("resolve-" + component.key, async () => {
            component.resolved = await this.orm.call(
                "cc.textile.bundle.composer",
                "composer_resolve_variant",
                [
                    component.garment_id || false,
                    component.garment_name || false,
                    component.colour_id || false,
                    component.colour_name || false,
                    component.size_id || false,
                    component.size_name || false,
                ]
            );
        }, 250);
    }

    // ── pricing roll-up (base + per customer type) ─────────────────────
    round2(value) {
        return Math.round((parseFloat(value) || 0) * 100) / 100;
    }
    num(value) {
        return parseFloat(value) || 0;
    }

    // Base price a piece contributes to its set for a given customer type.
    // Default = the piece's base price unless that customer-type cell is overridden.
    componentCtPrice(component, ctId) {
        if (component.ct_overridden[ctId]) {
            return this.num(component.ct_prices[ctId]);
        }
        return this.num(component.price);
    }

    // Auto set total = Σ (piece price × piece qty); existing sets use their own price.
    setBaseTotal(setBlock) {
        if (setBlock.mode === "existing") {
            return setBlock.existing_set ? this.num(setBlock.existing_set.price) : 0;
        }
        return setBlock.components.reduce(
            (sum, c) => sum + this.num(c.price) * this.num(c.quantity),
            0
        );
    }
    setCtBaseTotal(setBlock, ctId) {
        if (setBlock.mode === "existing") {
            if (!setBlock.existing_set) {
                return 0;
            }
            const ctPrices = setBlock.existing_set.ct_prices || {};
            const value = ctPrices[ctId];
            return value === undefined || value === null
                ? this.num(setBlock.existing_set.price)
                : this.num(value);
        }
        return setBlock.components.reduce(
            (sum, c) => sum + this.componentCtPrice(c, ctId) * this.num(c.quantity),
            0
        );
    }

    // Auto bundle total = Σ (effective set price × set qty).
    bundleBaseTotal() {
        return this.state.sets.reduce(
            (sum, s) => sum + this.num(s.price) * this.num(s.quantity),
            0
        );
    }
    bundleCtBaseTotal(ctId) {
        return this.state.sets.reduce(
            (sum, s) => sum + this.num(s.ct_prices[ctId]) * this.num(s.quantity),
            0
        );
    }

    // Re-flow every total that the user has NOT manually overridden. Overridden
    // fields keep their value (with a "reset to auto" affordance in the UI).
    recomputeTotals() {
        const cts = this.state.customerTypes;
        for (const setBlock of this.state.sets) {
            if (setBlock.mode !== "existing") {
                for (const component of setBlock.components) {
                    for (const ct of cts) {
                        if (!component.ct_overridden[ct.id]) {
                            component.ct_prices[ct.id] = this.round2(component.price);
                        }
                    }
                }
            }
            if (!setBlock.price_overridden) {
                setBlock.price = this.round2(this.setBaseTotal(setBlock));
            }
            for (const ct of cts) {
                if (!setBlock.ct_overridden[ct.id]) {
                    setBlock.ct_prices[ct.id] = this.round2(this.setCtBaseTotal(setBlock, ct.id));
                }
            }
        }
        if (!this.state.bundle.price_overridden) {
            this.state.bundle.price = this.round2(this.bundleBaseTotal());
        }
        for (const ct of cts) {
            if (!this.state.bundle.ct_overridden[ct.id]) {
                this.state.bundle.ct_prices[ct.id] = this.round2(this.bundleCtBaseTotal(ct.id));
            }
        }
    }

    // ── price / quantity input handlers ────────────────────────────────
    onComponentPriceInput(component, ev) {
        component.price = this.num(ev.target.value);
        this.recomputeTotals();
    }
    onComponentQtyInput(component, ev) {
        component.quantity = this.num(ev.target.value);
        this.recomputeTotals();
    }
    onComponentCtInput(component, ct, ev) {
        component.ct_prices[ct.id] = this.num(ev.target.value);
        component.ct_overridden[ct.id] = true;
        this.recomputeTotals();
    }
    resetComponentCt(component, ct) {
        component.ct_overridden[ct.id] = false;
        this.recomputeTotals();
    }

    onSetQtyInput(setBlock, ev) {
        setBlock.quantity = this.num(ev.target.value);
        this.recomputeTotals();
    }
    onSetPriceInput(setBlock, ev) {
        setBlock.price = this.num(ev.target.value);
        setBlock.price_overridden = true;
        this.recomputeTotals();
    }
    resetSetPrice(setBlock) {
        setBlock.price_overridden = false;
        this.recomputeTotals();
    }
    onSetCtInput(setBlock, ct, ev) {
        setBlock.ct_prices[ct.id] = this.num(ev.target.value);
        setBlock.ct_overridden[ct.id] = true;
        this.recomputeTotals();
    }
    resetSetCt(setBlock, ct) {
        setBlock.ct_overridden[ct.id] = false;
        this.recomputeTotals();
    }

    onBundlePriceInput(ev) {
        this.state.bundle.price = this.num(ev.target.value);
        this.state.bundle.price_overridden = true;
        this.recomputeTotals();
    }
    resetBundlePrice() {
        this.state.bundle.price_overridden = false;
        this.recomputeTotals();
    }
    onBundleCtInput(ct, ev) {
        this.state.bundle.ct_prices[ct.id] = this.num(ev.target.value);
        this.state.bundle.ct_overridden[ct.id] = true;
        this.recomputeTotals();
    }
    resetBundleCt(ct) {
        this.state.bundle.ct_overridden[ct.id] = false;
        this.recomputeTotals();
    }

    ctPayload(dict) {
        const out = {};
        for (const ct of this.state.customerTypes) {
            out[ct.id] = this.round2(dict[ct.id]);
        }
        return out;
    }

    // ── validation ─────────────────────────────────────────────────────
    setStatus(setBlock) {
        if (setBlock.mode === "existing") {
            return setBlock.existing_set ? "ok" : "missing";
        }
        if (!(setBlock.name || "").trim() || !setBlock.components.length) {
            return "missing";
        }
        for (const component of setBlock.components) {
            if (!(component.garment_name || "").trim()) {
                return "missing";
            }
        }
        return "ok";
    }

    get canCreate() {
        if (!(this.state.bundle.name || "").trim() || !this.state.sets.length) {
            return false;
        }
        return this.state.sets.every((setBlock) => this.setStatus(setBlock) === "ok");
    }

    // ── create ─────────────────────────────────────────────────────────
    buildPayload() {
        return {
            bundle_name: this.state.bundle.name,
            bundle_price: parseFloat(this.state.bundle.price) || 0,
            bundle_ct_prices: this.ctPayload(this.state.bundle.ct_prices),
            category_id: this.state.bundle.category_id || false,
            public_categ_ids: this.state.bundle.public_categ_ids || [],
            publish: !!this.state.bundle.publish,
            sets: this.state.sets.map((setBlock) => {
                if (setBlock.mode === "existing") {
                    return {
                        mode: "existing",
                        existing_set_id: setBlock.existing_set ? setBlock.existing_set.id : false,
                        quantity: parseFloat(setBlock.quantity) || 1,
                    };
                }
                return {
                    mode: "new",
                    set_name: setBlock.name,
                    set_price: parseFloat(setBlock.price) || 0,
                    set_ct_prices: this.ctPayload(setBlock.ct_prices),
                    quantity: parseFloat(setBlock.quantity) || 1,
                    components: setBlock.components.map((component) => ({
                        role_name: component.role_name,
                        garment_tmpl_id: component.garment_id || false,
                        garment_name: component.garment_name || false,
                        colour_value_id: component.colour_id || false,
                        colour_name: component.colour_name || false,
                        size_value_id: component.size_id || false,
                        size_name: component.size_name || false,
                        price: parseFloat(component.price) || 0,
                        ct_prices: this.ctPayload(component.ct_prices),
                        quantity: parseFloat(component.quantity) || 1,
                        on_hand_qty:
                            component.on_hand_qty === "" || component.on_hand_qty === null
                                ? false
                                : parseFloat(component.on_hand_qty),
                    })),
                };
            }),
        };
    }

    async createBundle() {
        if (!this.canCreate || this.state.saving) {
            this.notification.add(
                _t("Enter a bundle name and a garment for every set row before creating."),
                { type: "danger" }
            );
            return;
        }
        this.state.saving = true;
        try {
            const action = await this.orm.call(
                "cc.textile.bundle.composer", "composer_create", [this.buildPayload()]
            );
            this.notification.add(_t("Bundle created."), { type: "success" });
            this.action.doAction(action);
        } catch (error) {
            this.state.saving = false;
            throw error;
        }
    }
}

registry.category("actions").add("cc_textile_bundle_composer", CcTextileBundleComposer);

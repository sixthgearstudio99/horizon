/**
 * SixthGear: Gift Trios (sections/sgs-gift-trios.liquid).
 * "Add all 3 to basket" adds the chosen size's three variants in one /cart/add.js call, then
 * opens the cart drawer. It tells the rest of the theme the same way the product form does (a
 * cart lines update event carrying the updated cart and the cart sections), so the cart icon
 * count and the drawer contents refresh. Plain DOM and fetch only: works in iPhone Safari.
 */
import { CartLinesUpdateEvent, CartErrorEvent } from '@shopify/events';

class SgsGiftTrio extends HTMLElement {
  connectedCallback() {
    this.button = this.querySelector('.sgs-trio__add');
    this.status = this.querySelector('.sgs-trio__status');
    if (!this.button || this.button.dataset.bound) return;
    this.button.dataset.bound = 'true';
    this.button.addEventListener('click', () => this.add());
    this.addEventListener('change', () => {
      if (this.status) this.status.textContent = '';
    });
  }

  /** @returns {number[]} the chosen size's three variant ids */
  chosenIds() {
    const input = /** @type {HTMLInputElement | null} */ (this.querySelector('.sgs-trio__tier-input:checked'));
    if (!input || input.disabled) return [];
    return (input.dataset.ids || '')
      .split(',')
      .map((id) => Number(id))
      .filter((id) => id > 0);
  }

  async add() {
    const ids = this.chosenIds();
    if (ids.length !== 3 || this.button.getAttribute('aria-busy') === 'true') return;

    this.button.setAttribute('aria-busy', 'true');
    if (this.status) this.status.textContent = '';

    const sectionIds = [];
    document.querySelectorAll('cart-items-component').forEach((el) => {
      if (el instanceof HTMLElement && el.dataset.sectionId) sectionIds.push(el.dataset.sectionId);
    });

    const deferred = CartLinesUpdateEvent.createPromise();
    this.dispatchEvent(
      new CartLinesUpdateEvent({
        action: 'add',
        context: 'product',
        lines: ids.map((id) => ({ merchandiseId: String(id), quantity: 1 })),
        promise: deferred.promise,
      })
    );

    try {
      const response = await fetch(window.Theme?.routes?.cart_add_url || '/cart/add.js', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({
          items: ids.map((id) => ({ id, quantity: 1 })),
          sections: sectionIds.join(','),
        }),
      });
      const data = await response.json();
      const cart = await this.fetchCart();

      if (!response.ok || data.status) {
        this.dispatchEvent(
          new CartErrorEvent({
            error: data.message || 'Add to cart failed',
            code: 'INVALID',
            detail: { description: data.description, errors: data.errors },
          })
        );
        deferred.resolve({
          cart: CartLinesUpdateEvent.createCartFromAjaxResponse(cart),
          detail: { didError: true, items: cart.items, source: 'sgs-gift-trio', itemCount: 3 },
        });
        this.say(data.description || this.dataset.error);
        return;
      }

      deferred.resolve({
        cart: CartLinesUpdateEvent.createCartFromAjaxResponse(cart),
        detail: {
          items: cart.items,
          source: 'sgs-gift-trio',
          itemCount: 3,
          sections: data.sections,
          didError: false,
        },
      });
      this.say(this.dataset.added);
      this.openDrawer();
    } catch (error) {
      console.error(error);
      deferred.reject(error);
      this.say(this.dataset.error);
    } finally {
      this.button.removeAttribute('aria-busy');
    }
  }

  /** The cart after the add: through the cart items component when there is one */
  async fetchCart() {
    const cartItems = document.querySelector('cart-items-component');
    if (cartItems) {
      await customElements.whenDefined('cart-items-component');
      if (typeof cartItems.fetchCartData === 'function') return cartItems.fetchCartData();
    }
    const response = await fetch(`${window.Theme?.routes?.cart_url || '/cart'}.js`, {
      headers: { Accept: 'application/json' },
    });
    return response.json();
  }

  openDrawer() {
    const drawer = document.getElementById('cart-drawer');
    if (drawer && typeof drawer.open === 'function') {
      // After the drawer's contents have been swapped for the new cart
      requestAnimationFrame(() => {
        if (!drawer.isOpen) drawer.open();
      });
    } else {
      window.location.href = window.Theme?.routes?.cart_url || '/cart';
    }
  }

  /** @param {string | undefined} message */
  say(message) {
    if (this.status && message) this.status.textContent = message;
  }
}

if (!customElements.get('sgs-gift-trio')) customElements.define('sgs-gift-trio', SgsGiftTrio);

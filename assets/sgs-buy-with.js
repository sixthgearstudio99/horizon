/**
 * SixthGear: "Buy it with" (blocks/sgs-buy-with.liquid). One tap adds the suggested print in one
 * /cart/add.js call, tells the rest of the theme the way the product form does (a cart lines update
 * event with the new cart and the cart sections, so the basket count and drawer refresh), then
 * opens the cart drawer. When the size changes, it takes the block from the page HTML Horizon
 * fetches for the new size, so the suggestion follows the chosen size. Plain DOM and fetch only:
 * works in iPhone Safari.
 */
import { CartLinesUpdateEvent, CartErrorEvent, StandardEvents } from '@shopify/events';

class SgsBuyWith extends HTMLElement {
  connectedCallback() {
    this.bind();
    if (this.listening) return;
    this.listening = true;
    this.section = this.closest('.shopify-section');
    this.onProductSelect = (event) => {
      event.promise
        ?.then((result) => {
          const html = result?.detail?.html;
          if (!html || !this.isConnected) return;
          const fresh = html.querySelector('sgs-buy-with');
          if (!fresh) {
            this.hidden = true;
            return;
          }
          this.hidden = false;
          for (const name of ['data-variant-id', 'data-added', 'data-error']) {
            this.setAttribute(name, fresh.getAttribute(name) || '');
          }
          this.innerHTML = fresh.innerHTML;
          this.bind();
        })
        .catch(() => {});
    };
    this.section?.addEventListener(StandardEvents.productSelect, this.onProductSelect);
  }

  disconnectedCallback() {
    this.section?.removeEventListener(StandardEvents.productSelect, this.onProductSelect);
    this.listening = false;
  }

  bind() {
    this.button = this.querySelector('.sgs-bw__add');
    this.status = this.querySelector('.sgs-bw__status');
    if (!this.button || this.button.dataset.bound) return;
    this.button.dataset.bound = 'true';
    this.button.addEventListener('click', () => this.add());
  }

  async add() {
    const id = Number(this.dataset.variantId);
    if (!id || this.button.getAttribute('aria-busy') === 'true') return;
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
        lines: [{ merchandiseId: String(id), quantity: 1 }],
        promise: deferred.promise,
      })
    );

    try {
      const response = await fetch(window.Theme?.routes?.cart_add_url || '/cart/add.js', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ items: [{ id, quantity: 1 }], sections: sectionIds.join(',') }),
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
          detail: { didError: true, items: cart.items, source: 'sgs-buy-with', itemCount: 1 },
        });
        this.say(data.description || this.dataset.error);
        return;
      }

      deferred.resolve({
        cart: CartLinesUpdateEvent.createCartFromAjaxResponse(cart),
        detail: { items: cart.items, source: 'sgs-buy-with', itemCount: 1, sections: data.sections, didError: false },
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

  async fetchCart() {
    const cartItems = document.querySelector('cart-items-component');
    if (cartItems) {
      await customElements.whenDefined('cart-items-component');
      if (typeof cartItems.fetchCartData === 'function') return cartItems.fetchCartData();
    }
    const response = await fetch(`${window.Theme?.routes?.cart_url || '/cart'}.js`, { headers: { Accept: 'application/json' } });
    return response.json();
  }

  openDrawer() {
    const drawer = document.getElementById('cart-drawer');
    if (drawer && typeof drawer.open === 'function') {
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

if (!customElements.get('sgs-buy-with')) customElements.define('sgs-buy-with', SgsBuyWith);

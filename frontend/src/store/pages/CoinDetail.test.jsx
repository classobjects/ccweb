// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { act, screen, waitFor } from '@testing-library/react'
import { Link, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// Only the method the page is supposed to call. That is deliberate: a page
// calling a method the real client does not have throws before it can
// render, and a mock listing every method would hide that.
// getShop is asked by Make an offer, which shows only while payments are on.
vi.mock('../../shared/api', () => ({
  api: { getCatalogItem: vi.fn(), getShop: vi.fn() },
}))

import { api } from '../../shared/api'
import CoinDetail from './CoinDetail'
import {
  adminAuth,
  customerAuth,
  emptyCart,
  emptyReference,
  renderWithProviders,
} from '../../test/helpers'

beforeEach(() => {
  vi.clearAllMocks()
  api.getShop.mockResolvedValue({ open: true, paypal_client_id: 'CLIENT' })
})

const COIN = {
  id: 7,
  title: 'Morgan Dollar 1921',
  price: '89.5',
  quantity_available: 2,
  item_code: 'CC-000007',
  grade_display: 'MS64',
  description: 'A lightly toned example.',
}

const show = (options = {}) =>
  renderWithProviders(
    <Routes>
      <Route path="/coin/:id" element={<CoinDetail />} />
    </Routes>,
    { route: '/coin/7', ...options },
  )

describe('CoinDetail', () => {
  it('loads the item named in the URL', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    show()

    expect(await screen.findByText('Morgan Dollar 1921')).toBeInTheDocument()
    // The id from the path, not a default: a page that ignored it would show
    // the right-looking coin for every URL.
    expect(api.getCatalogItem).toHaveBeenCalledWith('7')
  })

  it('shows the price, stock and specifications', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    show()

    expect(await screen.findByText('$89.50')).toBeInTheDocument()
    expect(screen.getByText('2 available')).toBeInTheDocument()
    expect(screen.getByText('CC-000007')).toBeInTheDocument()
    expect(screen.getByText('MS64')).toBeInTheDocument()
  })

  it('shows a running sale struck through, with the percent off', async () => {
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      price: '150.00',
      regular_price: '200.00',
      sale_ends: null,
    })
    const { container } = show()

    expect(await screen.findByText('25% off')).toBeInTheDocument()
    expect(container.querySelector('s')).toHaveTextContent('Was $200.00')
    expect(screen.getByText('$150.00')).toBeInTheDocument()
    // A sale until taken off has no last day to give.
    expect(screen.queryByText(/Sale ends/)).toBeNull()
  })

  it('adds the coin to the cart', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    const cart = emptyCart()
    show({ cart })

    const button = await screen.findByRole('button', { name: 'Add to cart' })
    button.click()
    expect(cart.add).toHaveBeenCalledWith(COIN, 1)
  })

  it('marks a sold coin SOLD and offers no way to buy it', async () => {
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      quantity_available: 0,
      is_sold: true,
    })
    show()

    expect(await screen.findByText('Sold', { selector: '.sold-band' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Add to cart' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Buy now' })).toBeNull()
    // The way back to it stays.
    expect(screen.getByRole('button', { name: 'Copy URL' })).toBeInTheDocument()
  })

  it('says Sold, not withdrawn, for a listing that sold elsewhere and offers no way to act', async () => {
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      quantity_available: 1,
      is_active: false,
      is_sold: true,
      accepts_offers: true,
    })
    show({ auth: customerAuth() })

    expect(await screen.findByText('Sold', { selector: '.sold-band' })).toBeVisible()
    expect(screen.queryByText('No longer for sale.')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Add to cart' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Buy now' })).toBeNull()
    expect(screen.queryByRole('button', { name: /offer/i })).toBeNull()
  })

  it('puts no SOLD band on a coin still for sale', async () => {
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      image_url: '/img/7.jpg',
    })
    show()

    await screen.findByText('Morgan Dollar 1921')
    expect(document.querySelector('.sold-band')).toBeNull()
  })

  it('Buy now puts the coin in the cart and goes to checkout', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    const cart = emptyCart()
    renderWithProviders(
      <Routes>
        <Route path="/coin/:id" element={<CoinDetail />} />
        <Route path="/cart" element={<p>The cart</p>} />
      </Routes>,
      { route: '/coin/7', cart },
    )

    await userEvent.click(await screen.findByRole('button', { name: 'Buy now' }))

    expect(cart.add).toHaveBeenCalledWith(COIN, 1)
    expect(await screen.findByText('The cart')).toBeInTheDocument()
  })

  it('Buy now does not add a second one of a coin already in the cart', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    const cart = emptyCart({ lines: [{ coin: COIN, quantity: 1 }] })
    renderWithProviders(
      <Routes>
        <Route path="/coin/:id" element={<CoinDetail />} />
        <Route path="/cart" element={<p>The cart</p>} />
      </Routes>,
      { route: '/coin/7', cart },
    )

    await userEvent.click(await screen.findByRole('button', { name: 'Buy now' }))

    expect(cart.add).not.toHaveBeenCalled()
    expect(await screen.findByText('The cart')).toBeInTheDocument()
  })

  it('Copy URL copies the page address and says so', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    show()

    await user.click(await screen.findByRole('button', { name: 'Copy URL' }))

    expect(writeText).toHaveBeenCalledWith(window.location.href)
    expect(await screen.findByRole('status')).toHaveTextContent('Copied')
  })

  it('Copy URL shows the address to copy by hand where the clipboard is refused', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    const user = userEvent.setup()
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
    show()

    await user.click(await screen.findByRole('button', { name: 'Copy URL' }))

    expect(await screen.findByLabelText("This item's address")).toHaveValue(
      window.location.href,
    )
  })

  it('shows the sales description as formatted text, not the description again', async () => {
    // Headed by its description, as an item with no title of its own is.
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      title: 'A lightly toned example.',
      sales_description: '<p>Bright <strong>luster</strong>.</p>',
    })
    show()

    expect(await screen.findByText('luster', { selector: 'strong' })).toBeVisible()
    expect(screen.getAllByText('A lightly toned example.')).toHaveLength(1)
  })

  it("shows a listing's own wording, which is not the heading", async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    show()

    expect(await screen.findByText('A lightly toned example.')).toBeVisible()
  })

  it('says a withdrawn listing is no longer for sale, and offers no way to add it', async () => {
    // The detail endpoint serves an administrator a listing that was ended
    // or paused with stock left. Its stock is not for sale: checkout
    // refuses it.
    api.getCatalogItem.mockResolvedValue({ ...COIN, is_active: false })
    const cart = emptyCart()
    show({ cart })

    expect(await screen.findByText('No longer for sale.')).toBeInTheDocument()
    expect(screen.queryByText('2 available')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Add to cart' })).toBeNull()
    expect(cart.add).not.toHaveBeenCalled()
  })

  it('reports a failed load rather than showing nothing', async () => {
    api.getCatalogItem.mockRejectedValue(new Error('that coin is not for sale'))
    show()
    expect(await screen.findByText('that coin is not for sale')).toBeInTheDocument()
  })

  it('names the type by its label, not its code', async () => {
    api.getCatalogItem.mockResolvedValue({ ...COIN, item_kind: 'bullion' })
    show({
      reference: emptyReference({
        tables: { item_kind: [{ code: 'bullion', label: 'Bullion' }] },
      }),
    })
    expect(await screen.findByText('Bullion')).toBeInTheDocument()
    expect(screen.queryByText('bullion')).toBeNull()
  })

  it('names the metal and denomination by the labels the API sends', async () => {
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      metal: 'manganese_brass',
      metal_label: 'Manganese Brass',
      denomination: 'usd_coin_1_00',
      denomination_label: 'Dollar',
    })
    show()
    expect(await screen.findByText('Manganese Brass')).toBeInTheDocument()
    expect(screen.getByText('Dollar')).toBeInTheDocument()
    expect(screen.queryByText('manganese_brass')).toBeNull()
    expect(screen.queryByText('usd_coin_1_00')).toBeNull()
  })

  it('never shows the previous entry while the next one loads', async () => {
    // A link from one entry to another changes the id without remounting
    // the page; the first coin must not stay on screen, under the second's
    // URL, until the second arrives.
    const user = userEvent.setup()
    let arrive
    api.getCatalogItem.mockImplementation((id) =>
      id === '7'
        ? Promise.resolve(COIN)
        : new Promise((resolve) => {
            arrive = resolve
          }),
    )
    renderWithProviders(
      <>
        <Link to="/coin/8">next</Link>
        <Routes>
          <Route path="/coin/:id" element={<CoinDetail />} />
        </Routes>
      </>,
      { route: '/coin/7' },
    )
    expect(await screen.findByText('Morgan Dollar 1921')).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'next' }))

    expect(screen.queryByText('Morgan Dollar 1921')).toBeNull()
    expect(screen.getByText('Loading...')).toBeInTheDocument()
    arrive({ ...COIN, id: 8, title: 'Peace Dollar 1922' })
    expect(await screen.findByText('Peace Dollar 1922')).toBeInTheDocument()
  })
})

// A LOT: a group of coins sold as one thing. Every item-describing field is
// null -- no single kind, grade, metal or year describes a group -- and so is
// every photograph, because a lot has none of its own. `members` is the whole
// description.
const LOT = {
  id: 12,
  title: 'Three Morgan Dollars, 1881-1883',
  description: 'A short date run.',
  price: '1200.00',
  quantity_available: 1,
  inventory_item_id: null,
  item_code: null,
  item_kind: null,
  country: null,
  year_start: null,
  grade_display: null,
  thumbnail_url: null,
  image_url: null,
  piece_count: 3,
  members: [
    {
      inventory_item_id: 7,
      item_code: 'CC-000007',
      title: '1881-S Morgan Dollar',
      description: 'Blast white.',
      country: 'US',
      year_start: 1881,
      denomination: 'usd_coin_1_00',
      denomination_label: 'Dollar',
      grade_display: 'MS64',
      piece_count: 1,
      thumbnail_url: '/media/thumb/aaa.jpg',
      image_url: '/media/web/aaa.jpg',
    },
    {
      inventory_item_id: 9,
      item_code: 'CC-000009',
      title: '1882-S Morgan Dollar',
      description: '',
      country: 'US',
      year_start: 1882,
      denomination: 'usd_coin_1_00',
      denomination_label: 'Dollar',
      grade_display: 'MS63',
      piece_count: 1,
      thumbnail_url: null,
      image_url: null,
    },
    {
      inventory_item_id: 11,
      item_code: 'CC-000011',
      title: '1883-O Morgan Dollar',
      description: '',
      country: 'US',
      year_start: 1883,
      denomination: 'usd_coin_1_00',
      denomination_label: 'Dollar',
      grade_display: 'MS62',
      piece_count: 1,
      thumbnail_url: null,
      image_url: null,
    },
  ],
}

describe('a lot in the shop', () => {
  it('lists the coins in a lot', async () => {
    // Every FIELDS key above is null for a lot, so the specifications table
    // renders nothing at all: without the members, the page is a title, a
    // price, and no description of what is being sold.
    api.getCatalogItem.mockResolvedValue(LOT)
    show()

    expect(await screen.findByText('1881-S Morgan Dollar')).toBeInTheDocument()
    expect(screen.getByText('1882-S Morgan Dollar')).toBeInTheDocument()
    expect(screen.getByText('1883-O Morgan Dollar')).toBeInTheDocument()
    expect(screen.getByText('US - 1881 - Dollar - MS64')).toBeInTheDocument()
  })

  it('says how many coins are in it, so the price is not read as one coin’s', async () => {
    api.getCatalogItem.mockResolvedValue(LOT)
    show()
    expect(await screen.findByText('Lot of 3 items')).toBeInTheDocument()
  })

  it('counts the pieces as well when a member is more than one object', async () => {
    // `piece_count` is summed over the members and a member may itself be a
    // roll or a mint set. Three entries and twenty-two objects are both true
    // and saying only one of them is how the wrong parcel is expected.
    api.getCatalogItem.mockResolvedValue({ ...LOT, piece_count: 22 })
    show()
    expect(await screen.findByText('Lot of 3 items, 22 pieces in all')).toBeVisible()
  })

  it('shows a photograph of the lot, taken from the coin that has one', async () => {
    // A lot's own `image_url` is null by design -- "its members carry theirs"
    // -- so without a member's picture the page shows none at all for
    // something being sold for 1200.00. The alt text says which coin it is
    // rather than passing it off as a photograph of the group.
    api.getCatalogItem.mockResolvedValue(LOT)
    show()

    const picture = await screen.findByRole('img', {
      name: '1881-S Morgan Dollar, one of the 3 items in this lot',
    })
    expect(picture).toHaveAttribute('src', '/media/web/aaa.jpg')
  })

  it('still lists the coins a sold lot held', async () => {
    // The detail endpoint serves an ended listing to an administrator.
    // `_lot_entry` reads
    // `members_held`, the past-tense question, so the list is FULL after a
    // sale -- `offered_items` would answer "none" for exactly the page the
    // owner looks back at. A page that hid the members
    // once the lot was sold would throw that away.
    api.getCatalogItem.mockResolvedValue({
      ...LOT,
      quantity_available: 0,
      is_sold: true,
      is_active: false,
    })
    show()

    expect(await screen.findByText('1881-S Morgan Dollar')).toBeInTheDocument()
    expect(screen.getByText('Lot of 3 items')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add to cart' })).toBeNull()
  })

  it("Ask a question links to the listing's thread", async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    show({ auth: customerAuth() })

    expect(await screen.findByRole('link', { name: 'Ask a question' })).toHaveAttribute(
      'href',
      '/messages?listing=7',
    )
  })

  it('offers no question on a sold entry', async () => {
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      quantity_available: 0,
      is_active: false,
      is_sold: true,
    })
    show({ auth: customerAuth() })

    expect(await screen.findByText('Sold', { selector: '.sold-band' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Ask a question' })).toBeNull()
  })

  it('sends a signed-out visitor who asks a question to sign in', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    show()

    expect(await screen.findByRole('link', { name: 'Ask a question' })).toHaveAttribute(
      'href',
      '/login',
    )
  })

  it('brings a signed-out visitor back to the question after signing in', async () => {
    /** Stands in for the sign-in page: says where it was asked to return to. */
    function CameFrom() {
      return <p>sign in, then {useLocation().state?.from}</p>
    }
    api.getCatalogItem.mockResolvedValue(COIN)
    renderWithProviders(
      <Routes>
        <Route path="/coin/:id" element={<CoinDetail />} />
        <Route path="/login" element={<CameFrom />} />
      </Routes>,
      { route: '/coin/7' },
    )

    await userEvent.click(await screen.findByRole('link', { name: 'Ask a question' }))

    expect(screen.getByText('sign in, then /messages?listing=7')).toBeInTheDocument()
  })

  it('offers Make an offer only on a listing that takes offers', async () => {
    api.getCatalogItem.mockResolvedValue({ ...COIN, accepts_offers: true })
    const { unmount } = show({ auth: customerAuth() })
    expect(
      await screen.findByRole('button', { name: 'Make an offer' }),
    ).toBeInTheDocument()
    unmount()

    api.getCatalogItem.mockResolvedValue({ ...COIN, accepts_offers: false })
    show({ auth: customerAuth() })
    await screen.findByText('Morgan Dollar 1921')
    expect(screen.queryByRole('button', { name: 'Make an offer' })).toBeNull()
  })

  it('offers no Make an offer while the shop takes no payments', async () => {
    api.getShop.mockResolvedValue({ open: true, paypal_client_id: null })
    api.getCatalogItem.mockResolvedValue({ ...COIN, accepts_offers: true })
    show({ auth: customerAuth() })

    await screen.findByText('Morgan Dollar 1921')
    await waitFor(() => expect(api.getShop).toHaveBeenCalled())
    await act(async () => {})
    expect(screen.queryByRole('button', { name: 'Make an offer' })).toBeNull()
  })

  it('sends a signed-out visitor who would make an offer to sign in', async () => {
    api.getCatalogItem.mockResolvedValue({ ...COIN, accepts_offers: true })
    show()

    expect(
      await screen.findByRole('link', { name: 'Sign in to make an offer' }),
    ).toHaveAttribute('href', '/login')
  })

  it('points a buyer with an open offer to it instead', async () => {
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      accepts_offers: true,
      open_offer_id: 3,
    })
    show({ auth: customerAuth() })

    expect(await screen.findByRole('link', { name: 'See your offer' })).toHaveAttribute(
      'href',
      '/offers',
    )
    expect(screen.queryByRole('button', { name: 'Make an offer' })).toBeNull()
  })

  it('offers staff no offer to make', async () => {
    api.getCatalogItem.mockResolvedValue({ ...COIN, accepts_offers: true })
    show({ auth: adminAuth() })

    await screen.findByText('Morgan Dollar 1921')
    expect(screen.queryByRole('button', { name: 'Make an offer' })).toBeNull()
    expect(screen.queryByRole('link', { name: /make an offer/ })).toBeNull()
  })

  it('offers staff no question to ask', async () => {
    api.getCatalogItem.mockResolvedValue(COIN)
    show({ auth: adminAuth() })

    await screen.findByText('Morgan Dollar 1921')
    expect(screen.queryByRole('link', { name: 'Ask a question' })).toBeNull()
  })

  it('leaves a single coin alone', async () => {
    // The other side of the branch: a coin must not sprout a "what is in
    // this lot" section, and its own photograph must still be its own.
    api.getCatalogItem.mockResolvedValue({
      ...COIN,
      image_url: '/media/web/bbb.jpg',
      members: [],
    })
    show()

    expect(await screen.findByText('CC-000007')).toBeInTheDocument()
    expect(screen.queryByText(/what is in this lot/i)).toBeNull()
    expect(screen.queryByText(/^Lot of/)).toBeNull()
    expect(screen.getByRole('img', { name: 'Morgan Dollar 1921' })).toHaveAttribute(
      'src',
      '/media/web/bbb.jpg',
    )
  })
})

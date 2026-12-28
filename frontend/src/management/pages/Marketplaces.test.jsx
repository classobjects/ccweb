// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, waitFor, within } from '@testing-library/react'
import { Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({
  api: {
    listMarketplaces: vi.fn(),
    createMarketplace: vi.fn(),
    connectMarketplace: vi.fn(),
    marketplaceChoices: vi.fn(),
    marketplaceCategories: vi.fn(),
    updateMarketplace: vi.fn(),
    checkMarketplace: vi.fn(),
    dismissMarketplaceOrder: vi.fn(),
    listSalesVenues: vi.fn(),
  },
}))
vi.mock('../leave', () => ({ leaveFor: vi.fn() }))

import { api } from '../api'
import { leaveFor } from '../leave'
import Marketplaces from './Marketplaces'
import { ApiError } from '../../shared/api'
import { adminAuth, emptyReference, renderWithProviders } from '../../test/helpers'
import { uncovered } from '../../test/helpCoverage'

// A platform added here and never signed in: no shop, off, nothing chosen.
const SIGNED_OUT = {
  id: 4,
  sales_venue_id: 3,
  venue_code: 'etsy',
  venue_name: 'Etsy',
  provider: 'etsy',
  shop_id: null,
  shop_name: null,
  is_enabled: false,
  signed_out: true,
  last_checked_at: null,
  last_error: null,
  settings: {
    shipping_profile_id: null,
    return_policy_id: null,
    readiness_state_id: null,
    categories: {},
  },
  attention: [],
  version: 1,
}

// The same platform signed in to its shop, its choices stored as numbers.
const SIGNED_IN = {
  ...SIGNED_OUT,
  shop_id: '5550001',
  shop_name: 'Class Objects',
  signed_out: false,
  is_enabled: true,
  last_checked_at: '2026-12-20T15:00:00Z',
  settings: {
    shipping_profile_id: 11,
    return_policy_id: 21,
    readiness_state_id: 31,
    categories: { coin: 1234 },
  },
  version: 3,
}

// The shop's own lists, ids as strings as `/choices` sends them.
const CHOICES = {
  shipping_profiles: [
    { id: '11', label: 'First class' },
    { id: '12', label: 'Priority' },
  ],
  return_policies: [{ id: '21', label: '14 days' }],
  readiness_states: [{ id: '31', label: 'Ships in 1 day' }],
  payment_policies: [],
  categories: [{ id: 1234, path: 'Collectibles > Coins' }],
}

// An eBay platform signed in, and what its account offers.
const EBAY = {
  ...SIGNED_IN,
  id: 5,
  sales_venue_id: 2,
  venue_code: 'ebay',
  venue_name: 'eBay',
  provider: 'ebay',
  shop_name: 'coinseller',
  settings: {
    fulfillment_policy_id: 61,
    return_policy_id: 62,
    payment_policy_id: null,
    postal_code: '06001',
    categories: {},
  },
}
const EBAY_CHOICES = {
  shipping_profiles: [{ id: '61', label: 'Insured mail' }],
  return_policies: [{ id: '62', label: '30 days' }],
  readiness_states: [],
  payment_policies: [{ id: '63', label: 'Pay at once' }],
  categories: [],
}

const VENUES = [
  { id: 7, code: 'whatnot', name: 'Whatnot', is_own_store: false, is_active: true },
  { id: 1, code: 'store', name: 'Web store', is_own_store: true, is_active: true },
  { id: 2, code: 'ebay', name: 'eBay', is_own_store: false, is_active: true },
  { id: 3, code: 'etsy', name: 'Etsy', is_own_store: false, is_active: true },
]

/** Where the page now is, so a test can see the query dropped. */
function Where() {
  const location = useLocation()
  return <output aria-label="address">{location.pathname + location.search}</output>
}

function renderPage(route = '/marketplaces') {
  return renderWithProviders(
    <Routes>
      <Route
        path="/marketplaces"
        element={
          <>
            <Marketplaces />
            <Where />
          </>
        }
      />
    </Routes>,
    {
      auth: adminAuth(),
      route,
      reference: emptyReference({
        tables: {
          item_kind: [
            { code: 'coin', label: 'Coin', is_active: true },
            { code: 'currency', label: 'Currency', is_active: true },
          ],
          series: [{ code: 'morgan_dollar', label: 'Morgan Dollar', is_active: true }],
          note_type: [],
          metal: [{ code: 'gold', label: 'Gold', is_active: true }],
        },
      }),
    },
  )
}

const section = () => screen.findByRole('region', { name: 'Etsy' })

beforeEach(() => {
  vi.resetAllMocks()
  api.listMarketplaces.mockResolvedValue([SIGNED_OUT])
  api.listSalesVenues.mockResolvedValue(VENUES)
  api.marketplaceChoices.mockResolvedValue(CHOICES)
})

describe('Marketplaces', () => {
  it('shows a signed-out connection with Connect', async () => {
    renderPage()
    const etsy = await section()
    expect(etsy).toHaveTextContent('Signed out')
    expect(etsy).toHaveTextContent('never checked')
    expect(within(etsy).getByRole('button', { name: 'Connect' })).toBeEnabled()
    // Nothing to check, and no shop to choose from, until it signs in.
    expect(within(etsy).getByRole('button', { name: 'Check now' })).toBeDisabled()
    expect(within(etsy).queryByLabelText('Shipping profile')).toBeNull()
    expect(api.marketplaceChoices).not.toHaveBeenCalled()
  })

  it('connects by asking the API, then going to the address it gives', async () => {
    const user = userEvent.setup()
    api.connectMarketplace.mockResolvedValue({
      authorize_url: 'https://www.etsy.com/oauth/connect?state=abc',
    })
    renderPage()
    const etsy = await section()
    await user.click(within(etsy).getByRole('button', { name: 'Connect' }))

    expect(api.connectMarketplace).toHaveBeenCalledWith(4)
    await waitFor(() =>
      expect(leaveFor).toHaveBeenCalledWith(
        'https://www.etsy.com/oauth/connect?state=abc',
      ),
    )
  })

  it('shows a refused Connect in place', async () => {
    const user = userEvent.setup()
    api.connectMarketplace.mockRejectedValue(
      new ApiError(409, 'ETSY_API_KEY not set on the server'),
    )
    renderPage()
    const etsy = await section()
    await user.click(within(etsy).getByRole('button', { name: 'Connect' }))
    expect(
      await screen.findByText('ETSY_API_KEY not set on the server'),
    ).toBeInTheDocument()
    expect(leaveFor).not.toHaveBeenCalled()
  })

  it.each([
    ['connected', 'Etsy is connected'],
    ['failed', 'Connecting to Etsy failed; try again'],
    ['refused', 'Etsy access was refused'],
  ])(
    'says how the return from Etsy went (%s), then drops the query',
    async (etsy, text) => {
      renderPage(`/marketplaces?etsy=${etsy}`)
      expect(await screen.findByText(text)).toBeInTheDocument()
      await waitFor(() =>
        expect(screen.getByRole('status', { name: 'address' })).toHaveTextContent(
          /^\/marketplaces$/,
        ),
      )
    },
  )

  it('shows the shop, its last check and error, and the choices made', async () => {
    api.listMarketplaces.mockResolvedValue([
      { ...SIGNED_IN, last_error: 'Etsy answered 429' },
    ])
    renderPage()
    const etsy = await section()
    expect(etsy).toHaveTextContent('Shop Class Objects')
    expect(etsy).toHaveTextContent('Signed in')
    expect(etsy).toHaveTextContent('Last error: Etsy answered 429')
    // The stored numbers match the shop's string ids.
    await waitFor(() =>
      expect(within(etsy).getByLabelText('Shipping profile')).toHaveDisplayValue(
        'First class',
      ),
    )
    expect(within(etsy).getByLabelText('Return policy')).toHaveDisplayValue('14 days')
    expect(within(etsy).getByLabelText('Processing profile')).toHaveDisplayValue(
      'Ships in 1 day',
    )
    expect(within(etsy).getByRole('combobox', { name: 'Coin category' })).toHaveValue(
      'Collectibles > Coins',
    )
    expect(
      within(etsy).getByRole('combobox', { name: 'Currency category' }),
    ).toHaveValue('')
    expect(within(etsy).getByRole('checkbox', { name: 'Enabled' })).toBeChecked()
  })

  it('shows a category whole, on as many lines as it needs', async () => {
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.marketplaceChoices.mockResolvedValue(CHOICES)
    renderPage()
    const coin = within(await section()).getByRole('combobox', {
      name: 'Coin category',
    })
    expect(coin.tagName).toBe('TEXTAREA')
    expect(coin).toHaveAttribute('rows', '3')
    await waitFor(() => expect(coin).toHaveValue('Collectibles > Coins'))
  })

  it('never shows an id: it says why a choice has no name', async () => {
    let answer
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.marketplaceChoices.mockReturnValue(
      new Promise((resolve) => {
        answer = resolve
      }),
    )
    renderPage()
    const etsy = await section()
    const shipping = within(etsy).getByLabelText('Shipping profile')
    const coin = within(etsy).getByRole('combobox', { name: 'Coin category' })
    expect(shipping).toHaveDisplayValue('Loading...')
    expect(coin).toHaveValue('Loading...')

    answer({ ...CHOICES, shipping_profiles: [], categories: [] })

    await waitFor(() =>
      expect(shipping).toHaveDisplayValue('No longer offered: choose again'),
    )
    expect(coin).toHaveValue('No longer offered: choose again')
    expect(etsy).not.toHaveTextContent('1234')
  })

  it('keeps a choice whose name could not be read', async () => {
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.marketplaceChoices.mockRejectedValue(new ApiError(502, 'Etsy is down'))
    renderPage()
    const etsy = await section()
    expect(await within(etsy).findByText('Etsy is down')).toBeInTheDocument()
    const shipping = within(etsy).getByLabelText('Shipping profile')
    expect(shipping).toHaveDisplayValue('Chosen; its name could not be read')
    expect(shipping).toHaveValue('11')
  })

  it("makes eBay's own choices, the ZIP code among them", async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([EBAY])
    api.marketplaceChoices.mockResolvedValue(EBAY_CHOICES)
    api.updateMarketplace.mockResolvedValue({ ...EBAY, version: 4 })
    renderPage()
    const ebay = await screen.findByRole('region', { name: 'eBay' })
    await within(ebay).findByRole('option', { name: 'Pay at once' })
    expect(within(ebay).getByLabelText('Shipping policy')).toHaveDisplayValue(
      'Insured mail',
    )
    expect(within(ebay).queryByLabelText('Processing profile')).toBeNull()
    expect(uncovered(document.body)).toEqual([])

    await user.selectOptions(within(ebay).getByLabelText('Payment policy'), '63')
    const zip = within(ebay).getByLabelText('Ships from ZIP code')
    expect(zip).toHaveValue('06001')
    await user.clear(zip)
    await user.type(zip, '06103')
    await user.click(within(ebay).getByRole('button', { name: 'Save choices' }))

    expect(api.updateMarketplace).toHaveBeenCalledWith(5, {
      settings: {
        fulfillment_policy_id: 61,
        return_policy_id: 62,
        payment_policy_id: 63,
        // Text, so its leading zero is kept.
        postal_code: '06103',
        categories: { coin: null, currency: null },
      },
      version: 3,
    })
  })

  it('files one series under a category of its own', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([
      {
        ...SIGNED_IN,
        settings: {
          ...SIGNED_IN.settings,
          categories: { coin: 1234, 'bullion/gold': 55 },
        },
      },
    ])
    api.marketplaceChoices.mockResolvedValue({
      ...CHOICES,
      categories: [...CHOICES.categories, { id: 55, path: 'Bullion > Gold' }],
    })
    api.marketplaceCategories.mockResolvedValue([{ id: 77, path: 'Coins > Morgan' }])
    api.updateMarketplace.mockResolvedValue(SIGNED_IN)
    renderPage()
    const etsy = await section()
    // The one saved is named, and can be taken off.
    await waitFor(() =>
      expect(within(etsy).getByRole('combobox', { name: 'Gold category' })).toHaveValue(
        'Bullion > Gold',
      ),
    )
    await user.click(within(etsy).getByRole('button', { name: 'Remove Gold' }))
    expect(within(etsy).queryByRole('combobox', { name: 'Gold category' })).toBeNull()

    await user.selectOptions(
      within(etsy).getByLabelText('A category of its own for'),
      'coin',
    )
    await user.selectOptions(
      within(etsy).getByLabelText('Which series'),
      'morgan_dollar',
    )
    await user.type(
      within(etsy).getByRole('combobox', { name: 'Morgan Dollar category' }),
      'morgan',
    )
    await user.click(
      await within(etsy).findByRole('option', { name: 'Coins > Morgan' }),
    )
    await user.click(within(etsy).getByRole('button', { name: 'Save choices' }))

    expect(api.updateMarketplace.mock.calls[0][1].settings.categories).toEqual({
      coin: 1234,
      currency: null,
      'bullion/gold': null,
      'coin/morgan_dollar': 77,
    })
  })

  it('says how the return from eBay went', async () => {
    renderPage('/marketplaces?ebay=connected')
    expect(await screen.findByText('eBay is connected')).toBeInTheDocument()
  })

  it('saves the choices as numbers, with the version loaded', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.marketplaceCategories.mockResolvedValue([
      { id: 6789, path: 'Coins & Money > Coins' },
    ])
    api.updateMarketplace.mockResolvedValue({ ...SIGNED_IN, version: 4 })
    renderPage()
    const etsy = await section()
    await within(etsy).findByRole('option', { name: 'Priority' })
    await user.selectOptions(within(etsy).getByLabelText('Shipping profile'), '12')
    const currency = within(etsy).getByRole('combobox', { name: 'Currency category' })
    await user.type(currency, 'coins')
    await waitFor(() =>
      expect(api.marketplaceCategories).toHaveBeenCalledWith(4, 'coins'),
    )
    await user.click(
      await within(etsy).findByRole('option', { name: 'Coins & Money > Coins' }),
    )
    await user.click(within(etsy).getByRole('button', { name: 'Save choices' }))

    expect(api.updateMarketplace).toHaveBeenCalledWith(4, {
      settings: {
        shipping_profile_id: 12,
        return_policy_id: 21,
        readiness_state_id: 31,
        categories: { coin: 1234, currency: 6789 },
      },
      version: 3,
    })
    // Said beside the button: the top of the page is off the screen by then.
    const said = await within(etsy).findByText('Saved the choices for Etsy')
    const row = within(etsy).getByRole('button', { name: 'Save choices' }).parentElement
    expect(row).toContainElement(said)
    // A choice changed since is not saved, so the page stops saying it is.
    await user.selectOptions(within(etsy).getByLabelText('Shipping profile'), '')
    expect(screen.queryByText('Saved the choices for Etsy')).toBeNull()
  })

  it('says beside Save choices why they were refused', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.updateMarketplace.mockRejectedValue(new Error('Changed by someone else'))
    renderPage()
    const etsy = await section()
    const save = await within(etsy).findByRole('button', { name: 'Save choices' })
    await user.selectOptions(within(etsy).getByLabelText('Shipping profile'), '')
    await user.click(save)
    expect(save.parentElement).toContainElement(
      await screen.findByText('Changed by someone else'),
    )
  })

  it('says nothing has changed instead of saving the same choices', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    renderPage()
    const etsy = await section()
    const save = await within(etsy).findByRole('button', { name: 'Save choices' })
    await user.click(save)
    expect(save.parentElement).toContainElement(
      await screen.findByText('Nothing has changed; no save needed'),
    )
    expect(api.updateMarketplace).not.toHaveBeenCalled()
  })

  it('turns a connection on and off with its version', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.updateMarketplace.mockResolvedValue({
      ...SIGNED_IN,
      is_enabled: false,
      version: 4,
    })
    renderPage()
    const etsy = await section()
    await user.click(within(etsy).getByRole('checkbox', { name: 'Enabled' }))

    expect(api.updateMarketplace).toHaveBeenCalledWith(4, {
      is_enabled: false,
      version: 3,
    })
    await waitFor(() =>
      expect(within(etsy).getByRole('checkbox', { name: 'Enabled' })).not.toBeChecked(),
    )
  })

  it('says how many listings are still for sale and turns off only when confirmed', async () => {
    const user = userEvent.setup()
    const message =
      '12 listings are still for sale on Etsy; ccweb will stop finding their sales'
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.updateMarketplace
      .mockRejectedValueOnce(
        new ApiError(409, message, { detail: message, still_for_sale: 12 }),
      )
      .mockResolvedValueOnce({ ...SIGNED_IN, is_enabled: false, version: 4 })
    renderPage()
    const etsy = await section()
    await user.click(within(etsy).getByRole('checkbox', { name: 'Enabled' }))

    expect(await within(etsy).findByText(`${message}.`)).toBeInTheDocument()
    expect(within(etsy).getByRole('checkbox', { name: 'Enabled' })).toBeChecked()

    await user.click(within(etsy).getByRole('button', { name: 'Turn off anyway' }))

    expect(api.updateMarketplace).toHaveBeenLastCalledWith(4, {
      is_enabled: false,
      confirm_active: true,
      version: 3,
    })
    await waitFor(() =>
      expect(within(etsy).getByRole('checkbox', { name: 'Enabled' })).not.toBeChecked(),
    )
    expect(within(etsy).queryByRole('button', { name: 'Turn off anyway' })).toBeNull()
  })

  it('shows a refusal to turn on in place', async () => {
    const user = userEvent.setup()
    api.updateMarketplace.mockRejectedValue(
      new ApiError(409, 'Connect Etsy first: this platform is signed out'),
    )
    renderPage()
    const etsy = await section()
    await user.click(within(etsy).getByRole('checkbox', { name: 'Enabled' }))
    expect(
      await screen.findByText('Connect Etsy first: this platform is signed out'),
    ).toBeInTheDocument()
  })

  it('checks now, says what the check did, and reads the page again', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.checkMarketplace.mockResolvedValue({
      recorded: 1,
      attention: 0,
      retried: 2,
      error: null,
    })
    renderPage()
    const etsy = await section()
    await user.click(within(etsy).getByRole('button', { name: 'Check now' }))

    expect(api.checkMarketplace).toHaveBeenCalledWith(4)
    expect(
      await screen.findByText(
        'Checked Etsy: 1 sale(s) recorded, 0 order(s) need attention, 2 listing(s) sent again.',
      ),
    ).toBeInTheDocument()
    await waitFor(() => expect(api.listMarketplaces).toHaveBeenCalledTimes(2))
  })

  it('shows a check refused while another runs', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    api.checkMarketplace.mockRejectedValue(
      new ApiError(409, 'A check is already running'),
    )
    renderPage()
    const etsy = await section()
    await user.click(within(etsy).getByRole('button', { name: 'Check now' }))
    expect(await screen.findByText('A check is already running')).toBeInTheDocument()
  })

  it('lists the orders that need attention, and dismisses one', async () => {
    const user = userEvent.setup()
    const order = {
      id: 9,
      connection_id: 4,
      external_order_id: '3141592653',
      external_status: 'paid',
      listing_id: 51,
      sales_order_id: null,
      tax_amount: '0.00',
      note: 'The item was already sold',
      created_at: '2026-12-20T16:00:00Z',
    }
    api.listMarketplaces
      .mockResolvedValueOnce([{ ...SIGNED_IN, attention: [order] }])
      .mockResolvedValue([SIGNED_IN])
    api.dismissMarketplaceOrder.mockResolvedValue(order)
    renderPage()
    const etsy = await section()
    const row = within(etsy).getByRole('row', { name: /^3141592653/ })
    expect(row).toHaveTextContent('The item was already sold')
    expect(row).toHaveTextContent('#51')
    await user.click(within(row).getByRole('button', { name: 'Dismiss' }))

    expect(api.dismissMarketplaceOrder).toHaveBeenCalledWith(9)
    expect(
      await within(etsy).findByText('Nothing needs attention.'),
    ).toBeInTheDocument()
  })

  it('adds a platform that is not connected yet', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValueOnce([]).mockResolvedValue([SIGNED_OUT])
    api.createMarketplace.mockResolvedValue(SIGNED_OUT)
    renderPage()
    const platform = await screen.findByLabelText('Platform')
    await screen.findByRole('option', { name: 'Etsy' })
    // Never the web store.
    expect(within(platform).queryByRole('option', { name: 'Web store' })).toBeNull()
    // Nor a platform ccweb cannot connect.
    expect(within(platform).queryByRole('option', { name: 'Whatnot' })).toBeNull()
    expect(uncovered(document.body)).toEqual([])
    await user.selectOptions(platform, '3')
    await user.click(screen.getByRole('button', { name: 'Add marketplace' }))

    expect(api.createMarketplace).toHaveBeenCalledWith(3, 'etsy')
    expect(await section()).toBeInTheDocument()
  })

  it('adds an eBay platform as eBay', async () => {
    const user = userEvent.setup()
    api.createMarketplace.mockResolvedValue(EBAY)
    renderPage()
    const platform = await screen.findByLabelText('Platform')
    await user.selectOptions(platform, 'eBay')
    await user.click(screen.getByRole('button', { name: 'Add marketplace' }))
    expect(api.createMarketplace).toHaveBeenCalledWith(2, 'ebay')
  })

  it('says to make the platform first when there is none', async () => {
    api.listMarketplaces.mockResolvedValue([])
    api.listSalesVenues.mockResolvedValue(
      VENUES.filter((v) => !['etsy', 'ebay'].includes(v.code)),
    )
    renderPage()

    expect(await screen.findByText(/^To connect Etsy or eBay, first/)).toBeVisible()
    expect(screen.queryByLabelText('Platform')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Add marketplace' })).toBeNull()
  })

  it('has nothing to pick once every platform is added', async () => {
    api.listMarketplaces.mockResolvedValue([SIGNED_IN, EBAY])
    renderPage()

    await screen.findByRole('region', { name: 'eBay' })
    await waitFor(() => expect(api.listSalesVenues).toHaveBeenCalled())
    expect(screen.queryByLabelText('Platform')).toBeNull()
    expect(screen.queryByText(/^To connect/)).toBeNull()
  })

  it('offers a second Etsy platform when only the first is added', async () => {
    api.listSalesVenues.mockResolvedValue([
      ...VENUES,
      { id: 9, code: 'etsy_2', name: 'Etsy', is_own_store: false, is_active: true },
    ])
    renderPage()

    const platform = await screen.findByLabelText('Platform')
    const values = within(platform)
      .getAllByRole('option')
      .map((option) => option.value)
    expect(values).toEqual(['', '2', '9'])
  })

  it('says why the platforms could not be read, not that Etsy is missing', async () => {
    api.listSalesVenues.mockRejectedValue(new ApiError(500, 'No platforms today'))
    renderPage()

    expect(await screen.findByText('No platforms today')).toBeInTheDocument()
    expect(screen.queryByText(/^To connect/)).toBeNull()
  })

  it('says to type in each Type box, and sends no search for one letter', async () => {
    const user = userEvent.setup()
    api.listMarketplaces.mockResolvedValue([{ ...SIGNED_IN, settings: {} }])
    renderPage()
    const etsy = await section()
    const coin = await within(etsy).findByRole('combobox', { name: 'Coin category' })

    expect(coin).toHaveAttribute('placeholder', 'Type to search, e.g. coins')
    await user.type(coin, 'c')
    await new Promise((resolve) => setTimeout(resolve, 400))
    expect(api.marketplaceCategories).not.toHaveBeenCalled()
  })

  it('explains every field and button', async () => {
    api.listMarketplaces.mockResolvedValue([SIGNED_IN])
    renderPage()
    const etsy = await section()
    await within(etsy).findByRole('option', { name: 'Priority' })
    for (const name of ['Connect again', 'Check now', 'Save choices']) {
      expect(within(etsy).getByRole('button', { name })).toHaveAttribute('data-help')
    }
    expect(uncovered(document.body)).toEqual([])
  })
})

// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'

import { useAuth } from '../shared/auth-context'
import RequireSignIn from '../shared/RequireSignIn'
import { sideFor } from '../shared/kinds'
import SiteLogo from '../shared/SiteLogo'
import { SHOP_NAME } from '../shared/site'
import { useRequest } from '../shared/useRequest'
import { api } from './api'
import ConsoleMenu from './ConsoleMenu'
import UserMenu from './UserMenu'
import { HelpBar, HelpProvider } from './HelpBar'
import AdminPeople from './pages/AdminPeople'
import Auctions from './pages/Auctions'
import BuyerOffers from './pages/BuyerOffers'
import { InventoryCoins, InventoryCurrency } from './pages/Inventory'
import Labels from './pages/Labels'
import Listings from './pages/Listings'
import Lists from './pages/Lists'
import Login from './pages/Login'
import Lots from './pages/Lots'
import Messages from './pages/Messages'
import NewPurchase from './pages/NewPurchase'
import OrderLookup from './pages/OrderLookup'
import Orders from './pages/Orders'
import Photos from './pages/Photos'
import NgcCerts from './pages/NgcCerts'
import PmgCerts from './pages/PmgCerts'
import Marketplaces from './pages/Marketplaces'
import Platforms from './pages/Platforms'
import Receiving from './pages/Receiving'
import Reports from './pages/Reports'
import ScanLabel from './pages/ScanLabel'
import { prefetchLabelReader } from './pages/scan/labelReader'
import SpotPrices from './pages/SpotPrices'
import Vocabularies from './pages/Vocabularies'

/**
 * Guard for the whole console rather than for each route.
 *
 * Per-route guarding is fine at four routes and is the pattern that leaks at
 * page five, because a new page is left unguarded by *omission* -- a failure
 * that does not announce itself. Sign-in is the one route outside the guard,
 * since a guard covering it would lock everyone out permanently. Signing in
 * is `RequireSignIn`'s, which sends the page asked for along as `from`;
 * this adds that the account must be an administrator.
 */
function RequireAdmin({ children }) {
  const { isAdmin } = useAuth()
  return (
    <RequireSignIn>
      {isAdmin ? (
        children
      ) : (
        <p className="error">This account does not have access to the console.</p>
      )}
    </RequireSignIn>
  )
}

/**
 * The console's front page: the inventory of the kind this installation
 * mostly deals in (`DEFAULT_ITEM_KIND`), so a currency dealer opens on the
 * currency list. Every kind but currency is in the coins list. If the
 * server cannot say, the coins list.
 */
function ConsoleHome() {
  const { data, error, busy } = useRequest('default-item-kind', api.defaultItemKind)
  if (busy && !error) return <p className="muted">Loading...</p>
  const side = error ? 'coin' : sideFor(data.item_kind)
  return (
    <Navigate
      to={side === 'currency' ? '/inventory/currency' : '/inventory/coins'}
      replace
    />
  )
}

/**
 * The console shell: the menu, the page, and the help band, in a column the
 * height of the window. Only the page scrolls, so every form fits between
 * the menu and the band and a field's explanation is always in sight.
 */
function Console() {
  // Once a signed-in console has loaded, fetch the label reader's files
  // while the browser is idle, so the first scan opens at once.
  useEffect(() => prefetchLabelReader(), [])

  return (
    <HelpProvider>
      <div className="app console-app">
        <header className="topbar">
          <span className="brand">
            <SiteLogo />
            <span className="brand-text">
              {SHOP_NAME}
              <span className="brand-sub">Console</span>
            </span>
          </span>

          <ConsoleMenu />

          <UserMenu />
        </header>

        <main className="content">
          <Routes>
            <Route path="/" element={<ConsoleHome />} />
            <Route path="/inventory/coins" element={<InventoryCoins />} />
            <Route path="/inventory/currency" element={<InventoryCurrency />} />
            <Route path="/labels" element={<Labels />} />
            <Route path="/scan" element={<ScanLabel />} />
            <Route path="/photos" element={<Photos />} />
            <Route path="/pmg-certs" element={<PmgCerts />} />
            <Route path="/ngc-certs" element={<NgcCerts />} />
            <Route path="/order-lookup" element={<OrderLookup />} />
            <Route path="/receiving" element={<Receiving />} />
            <Route path="/purchases" element={<NewPurchase />} />
            {/* A second address for the same page, so links and bookmarks to it
                still land. */}
            <Route path="/purchases/new" element={<NewPurchase />} />
            <Route path="/sales" element={<Orders />} />
            {/* An older address for the same page, so links and bookmarks to it
                still land -- on /sales, where the menu marks the page shown. */}
            <Route path="/orders" element={<Navigate to="/sales" replace />} />
            <Route path="/messages" element={<Messages />} />
            <Route path="/messages/:id" element={<Messages />} />
            <Route path="/buyer-offers" element={<BuyerOffers />} />
            <Route path="/people" element={<AdminPeople />} />
            <Route path="/listings" element={<Listings />} />
            <Route path="/lots" element={<Lots />} />
            <Route path="/auctions" element={<Auctions />} />
            <Route path="/marketplaces" element={<Marketplaces />} />
            <Route path="/platforms" element={<Platforms />} />
            <Route path="/spot-prices" element={<SpotPrices />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/vocabularies" element={<Vocabularies />} />
            <Route path="/lists" element={<Lists />} />
            <Route path="*" element={<p className="muted">Page not found.</p>} />
          </Routes>
        </main>
        <HelpBar />
      </div>
    </HelpProvider>
  )
}

/**
 * The console's routes: sign-in on its own, and every other address inside
 * the administrator guard, so a page added to the shell is guarded with it.
 */
export default function ManagementApp() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route
        path="*"
        element={
          <RequireAdmin>
            <Console />
          </RequireAdmin>
        }
      />
    </Routes>
  )
}

// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import SalesDescriptionEditor from './SalesDescriptionEditor'
import { inertSalesHtml } from './sales-html'

function Holder({ start = '', onChange = () => {} }) {
  const [value, setValue] = useState(start)
  return (
    <SalesDescriptionEditor
      value={value}
      onChange={(html) => {
        setValue(html)
        onChange(html)
      }}
    />
  )
}

describe('SalesDescriptionEditor', () => {
  it('shows the saved text formatted, in a box to write in', () => {
    render(<Holder start="<p>Bright <strong>luster</strong></p>" />)
    const box = screen.getByRole('textbox', { name: 'Sales description' })
    expect(box).toHaveAttribute('contenteditable', 'true')
    expect(box.querySelector('strong')).toHaveTextContent('luster')
  })

  it('reports what is typed in the box', () => {
    const onChange = vi.fn()
    render(<Holder onChange={onChange} />)
    const box = screen.getByRole('textbox', { name: 'Sales description' })
    box.innerHTML = '<p>Typed</p>'
    fireEvent.input(box)
    expect(onChange).toHaveBeenLastCalledWith('<p>Typed</p>')
  })

  it('HTML view edits the markup, and the formatted view shows it after', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<Holder start="<p>One</p>" onChange={onChange} />)

    await user.click(screen.getByRole('button', { name: 'HTML view' }))
    const source = screen.getByRole('textbox', { name: 'Sales description HTML' })
    expect(source).toHaveValue('<p>One</p>')
    await user.clear(source)
    await user.type(source, '<p>Two <em>now</em></p>')
    expect(onChange).toHaveBeenLastCalledWith('<p>Two <em>now</em></p>')

    await user.click(screen.getByRole('button', { name: 'Formatted view' }))
    const box = screen.getByRole('textbox', { name: 'Sales description' })
    expect(box.querySelector('em')).toHaveTextContent('now')
  })

  it('refuses a link to anything but a web or mail address', async () => {
    const user = userEvent.setup()
    render(<Holder start="<p>Text</p>" />)

    await user.click(screen.getByRole('button', { name: 'Link' }))
    const address = screen.getByRole('textbox', { name: 'Link address' })
    await user.clear(address)
    await user.type(address, 'javascript:alert(1)')
    await user.click(screen.getByRole('button', { name: 'Add link' }))

    expect(screen.getByText(/A link starts with https:\/\//)).toBeVisible()
  })

  it('offers every formatting the store keeps', () => {
    render(<Holder />)
    for (const name of [
      'Bold',
      'Italic',
      'Bulleted list',
      'Numbered list',
      'Heading',
      'Quotation',
      'Paragraph',
      'Link',
    ]) {
      expect(screen.getByRole('button', { name })).toBeInTheDocument()
    }
  })

  it('puts nothing that could run into the box', () => {
    render(
      <Holder
        start={'<p onclick="x()">Hi</p><img src="x" onerror="x()"><script>x()</script>'}
      />,
    )
    const box = screen.getByRole('textbox', { name: 'Sales description' })
    expect(box.innerHTML).toBe('<p>Hi</p>')
  })
})

describe('inertSalesHtml', () => {
  it('keeps the tags the store keeps, and a web link', () => {
    const html =
      '<h3>A</h3><p><b>b</b> <i>i</i> <u>u</u> <a href="https://x.example">x</a></p>' +
      '<ul><li>l</li></ul><blockquote>q</blockquote>'
    expect(inertSalesHtml(html)).toBe(html)
  })

  it('unwraps other tags to their text and drops attributes and scripts', () => {
    expect(
      inertSalesHtml(
        '<div class="c"><span style="color:red">kept</span></div>' +
          '<a href="javascript:x()">click</a><style>p{}</style><iframe></iframe>',
      ),
    ).toBe('<p>kept</p>click')
  })

  it('is empty for nothing', () => {
    expect(inertSalesHtml('')).toBe('')
  })
})

import { type Page, expect, test } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const E3_REPLY = fileURLToPath(
  new URL('../../api/synth_out/scenarios/E3/reply/address_proof_electricity.pdf', import.meta.url),
)

async function runScenario(page: Page, title: string) {
  await page.goto('/')
  await page.getByRole('button', { name: `Run scenario: ${title}` }).click()
  await page.waitForURL(/\/runs\/[0-9a-f-]+$/)
}

const stages = (page: Page) => page.getByRole('list', { name: 'Stages' }).locator(':scope > li')

test('dashboard loads', async ({ page }) => {
  await page.goto('/dashboard')
  await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible()
  await expect(page.getByRole('tab', { name: 'Vendors' })).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('tab', { name: 'Evaluation' }).click()
  await expect(page.getByRole('tabpanel')).toBeVisible()
})

test('clean vendor is approved and every stage settles', async ({ page }) => {
  await runScenario(page, 'Clean vendor')
  await expect(page.getByRole('heading', { name: 'Approved', level: 2 })).toBeVisible()
  await expect(stages(page)).toHaveCount(9)
  await expect(stages(page).filter({ hasText: /Waiting|In progress/ })).toHaveCount(0)
})

test('missing document: vendor replies through the portal and the same run is approved', async ({
  page,
  context,
}) => {
  await runScenario(page, 'Address proof missing')
  await expect(page.getByRole('heading', { name: 'Pending: awaiting the vendor' })).toBeVisible()
  const link = await page.getByRole('link', { name: 'Open the vendor’s link' }).getAttribute('href')
  expect(link).toMatch(/\/portal\//)

  const portal = await context.newPage()
  await portal.goto(link!)
  await expect(portal.getByRole('heading', { name: 'A few things to finish your onboarding' })).toBeVisible()
  await portal.locator('input[type=file]').first().setInputFiles(E3_REPLY)
  await portal.getByRole('button', { name: 'Send to us' }).click()
  await expect(portal.getByText('Thanks — we’re checking your documents now.')).toBeVisible()

  await expect(page.getByRole('heading', { name: 'Approved', level: 2 })).toBeVisible()
  await expect(page.getByText('Resumed with the new information')).toBeAttached()
})

test('fraud ring is rejected and the link to the rejected vendor is shown', async ({ page }) => {
  await runScenario(page, 'Fraud ring — shares a bank account with a rejected vendor')
  await expect(page.getByRole('heading', { name: 'Rejected', level: 2 })).toBeVisible()
  // A failing graph stage opens by itself; open it if it did not.
  const show = page.getByRole('button', { name: /Show graph/ })
  if (await show.count()) await show.click()
  await expect(page.getByRole('button', { name: /Hide graph/ })).toBeVisible()
  await expect(page.getByText(/Apex Global Traders/).first()).toBeVisible()
})

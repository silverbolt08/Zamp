import { Link } from 'react-router-dom'
import { PageHeading } from '../components/PageHeading'

export function NotFoundPage() {
  return (
    <>
      <PageHeading title="Page not found">
        This address does not match any page. Check the link, or start a new vendor check.
      </PageHeading>
      <p className="mt-6">
        <Link to="/" className="font-semibold text-brand underline underline-offset-4">
          Submit a vendor
        </Link>
      </p>
    </>
  )
}

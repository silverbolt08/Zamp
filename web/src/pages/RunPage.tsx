import { useParams } from 'react-router-dom'
import { PageHeading } from '../components/PageHeading'

export function RunPage() {
  const { id } = useParams<{ id: string }>()
  return (
    <PageHeading title="Vendor check">
      Run {id}. Each check, its evidence and the decision appear here live in Phase 3.
    </PageHeading>
  )
}

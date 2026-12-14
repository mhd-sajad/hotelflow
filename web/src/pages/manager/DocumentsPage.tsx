/** Documents tab (SPEC §11.1): PDFs with status, coverage checklist with "Missing info" answers. */
import { DocumentsPanel } from '@/components/forms/DocumentsPanel'
import { PageHeader } from '@/components/PageHeader'
import { useManager } from './context'

export function DocumentsPage() {
  const { slug, token, timezone, handleError } = useManager()
  return (
    <div>
      <PageHeader title="Documents" description="The guest agent answers policy questions only from these documents and names the section." />
      <DocumentsPanel slug={slug} token={token} timezone={timezone} onError={handleError} />
    </div>
  )
}

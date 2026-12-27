/** Settings tab (SPEC §11.1): check-in/checkout times, cancellation cutoff, max advance days. */
import { api } from '@/api'
import { SettingsForm } from '@/components/forms/SettingsForm'
import { PageHeader } from '@/components/PageHeader'
import { Card, CardContent } from '@/components/ui/card'
import { ErrorBox, Loading } from '@/components/ui/feedback'
import { useManager, useManagerData } from './context'

export function SettingsPage() {
  const { slug, token, handleError } = useManager()
  const { data, error, loading, reload, setData } = useManagerData((s, t) => api.getSettings(s, t))
  return (
    <div>
      <PageHeader title="Settings" description="The guest agent reads these on every turn; they are never taken from the policy PDF." />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && (
        <Card>
          <CardContent className="pt-4">
            <SettingsForm
              initial={data}
              sections={['basics', 'times', 'cutoff']}
              onSubmit={async (v) => {
                try {
                  setData(await api.updateSettings(slug, token, v))
                } catch (e) {
                  handleError(e)
                  throw e
                }
              }}
            />
          </CardContent>
        </Card>
      )}
    </div>
  )
}

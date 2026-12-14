/**
 * Policy PDF upload + document list + coverage checklist with "Missing info" answers
 * (BR-61, BR-62, AC-12, AC-17). Used by the Documents tab and wizard step 8.
 */
import { AlertTriangle, CheckCircle2, FileUp, MessageSquareText } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, type CoverageItem, type HotelDocument, type LiveEvent } from '@/api'
import { DocStatusBadge } from '@/components/badges'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, ErrorBox, Loading } from '@/components/ui/feedback'
import { Textarea } from '@/components/ui/form'
import { Table, Td, Th } from '@/components/ui/table'
import { formatDateTime } from '@/lib/dates'

export function DocumentsPanel({
  slug,
  token,
  timezone,
  onError,
}: {
  slug: string
  token: string
  timezone: string
  onError?: (e: unknown) => void
}) {
  const [docs, setDocs] = useState<HotelDocument[] | null>(null)
  const [coverage, setCoverage] = useState<CoverageItem[] | null>(null)
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [error, setError] = useState<unknown>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [saving, setSaving] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const fail = (e: unknown) => {
    onError?.(e)
    setError(e)
  }
  const load = () => {
    api.listDocuments(slug, token).then(setDocs).catch(fail)
    api.getCoverage(slug, token).then(setCoverage).catch(fail)
  }
  useEffect(load, [slug, token]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(
    () =>
      api.subscribeLive(slug, token, (e: LiveEvent) => {
        if (e.type === 'document') load()
      }),
    [slug, token], // eslint-disable-line react-hooks/exhaustive-deps
  )

  async function upload(file: File) {
    setUploading(true)
    setError(null)
    setNotice(null)
    try {
      const r = await api.uploadDocument(slug, token, file)
      setNotice(r.duplicate ? 'This exact file is already live, so it was skipped.' : `Uploaded ${file.name}. Processing and the coverage check run now.`)
      load()
    } catch (e) {
      fail(e)
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  async function saveAnswers() {
    const list = Object.entries(answers)
      .filter(([, a]) => a.trim())
      .map(([question_key, answer]) => ({ question_key, answer }))
    if (!list.length) return
    setSaving(true)
    setError(null)
    try {
      setCoverage(await api.saveCoverageAnswers(slug, token, list))
      setAnswers({})
      setNotice('Answers saved to the manager FAQ. The guest agent uses them from now on.')
      api.listDocuments(slug, token).then(setDocs).catch(fail)
    } catch (e) {
      fail(e)
    } finally {
      setSaving(false)
    }
  }

  const missing = coverage?.filter((c) => c.status === 'missing') ?? []
  const processing = docs?.some((d) => d.status === 'processing')

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>Policy document</CardTitle>
          <CardDescription>
            Upload your house rules / FAQ as a PDF. Prices, rooms, extras and times come from your settings, not the PDF.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <div>
            <input ref={fileRef} type="file" accept="application/pdf,.pdf" className="sr-only" id="pdf-upload" onChange={(e) => e.target.files?.[0] && void upload(e.target.files[0])} />
            <Button onClick={() => fileRef.current?.click()} disabled={uploading}>
              <FileUp /> {uploading ? 'Uploading…' : 'Upload PDF'}
            </Button>
          </div>
          {notice && <p className="text-sm text-emerald-700">{notice}</p>}
          <ErrorBox error={error} />
          {!docs && <Loading />}
          {docs?.length === 0 && <Empty>No documents yet.</Empty>}
          {docs && docs.length > 0 && (
            <Table>
              <thead>
                <tr>
                  <Th>File</Th>
                  <Th>Kind</Th>
                  <Th>Version</Th>
                  <Th>Status</Th>
                  <Th>Uploaded</Th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id}>
                    <Td>
                      {d.filename}
                      {d.page_count != null && <span className="text-xs text-slate-500"> · {d.page_count} pages</span>}
                      {d.error && <p className="text-xs text-red-700">{d.error}</p>}
                    </Td>
                    <Td>{d.kind === 'manager_faq' ? 'Manager FAQ' : 'Policy PDF'}</Td>
                    <Td>v{d.version}</Td>
                    <Td>
                      <DocStatusBadge status={d.status} />
                    </Td>
                    <Td className="whitespace-nowrap">{formatDateTime(d.uploaded_at, timezone)}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Coverage check</CardTitle>
          <CardDescription>Common guest questions checked against your documents after every upload.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {processing && <p className="text-sm text-sky-700">A document is processing; results update when it's ready.</p>}
          {!coverage && <Loading />}
          {coverage?.length === 0 && <Empty>Upload a policy PDF to run the coverage check.</Empty>}
          {missing.length > 0 && (
            <div className="rounded-lg border border-amber-300 bg-amber-50 p-3">
              <p className="mb-2 flex items-center gap-2 font-medium text-amber-900">
                <AlertTriangle className="size-4" /> Missing info ({missing.length})
              </p>
              <p className="mb-3 text-sm text-amber-900">Your document doesn't answer these. Write a short answer and the guest agent will use it.</p>
              <div className="flex flex-col gap-3">
                {missing.map((c) => (
                  <label key={c.question_key} className="flex flex-col gap-1 text-sm">
                    <span className="font-medium">{c.question}</span>
                    <Textarea
                      className="min-h-14"
                      maxLength={500}
                      placeholder="Short answer for guests"
                      value={answers[c.question_key] ?? ''}
                      onChange={(e) => setAnswers((a) => ({ ...a, [c.question_key]: e.target.value }))}
                    />
                  </label>
                ))}
              </div>
              <Button className="mt-3" disabled={saving || !Object.values(answers).some((a) => a.trim())} onClick={() => void saveAnswers()}>
                {saving ? 'Saving…' : 'Save answers'}
              </Button>
            </div>
          )}
          {coverage && coverage.length > 0 && (
            <ul className="grid gap-1 text-sm sm:grid-cols-2">
              {coverage.map((c) => (
                <li key={c.question_key} className="flex items-start gap-2">
                  {c.status === 'covered' && <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" />}
                  {c.status === 'answered' && <MessageSquareText className="mt-0.5 size-4 shrink-0 text-sky-600" />}
                  {c.status === 'missing' && <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" />}
                  <span>
                    {c.question} <span className="text-xs text-slate-500">({c.status})</span>
                    {c.manager_answer && <span className="block text-xs text-slate-600">“{c.manager_answer}”</span>}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

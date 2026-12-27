/**
 * Policy PDF upload + document list + coverage checklist with "Missing info" answers
 * (BR-61, BR-62, AC-12, AC-17). Used by the Documents tab and wizard step 8.
 *
 * The API answers an upload with 202 and processes the PDF in the background; the list updates
 * from live events and, as a fallback, every few seconds while a document is processing.
 * "Archive" takes a live document out of use (status `superseded`).
 */
import { AlertTriangle, CheckCircle2, FileUp, MessageSquareText } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, type CoverageItem, type HotelDocument, type LiveEvent } from '@/api'
import { DocStatusBadge } from '@/components/badges'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, ErrorBox, Loading, Spinner } from '@/components/ui/feedback'
import { Textarea } from '@/components/ui/form'
import { Table, Td, Th } from '@/components/ui/table'
import { formatDateTime } from '@/lib/dates'
import { plural } from '@/lib/labels'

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
  const [confirmArchive, setConfirmArchive] = useState<string | null>(null)
  const [archiving, setArchiving] = useState(false)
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
      api.subscribeLive(
        slug,
        token,
        (e: LiveEvent) => {
          if (e.type === 'document') load()
        },
        undefined,
        load, // reconnected: documents may have changed meanwhile
      ),
    [slug, token], // eslint-disable-line react-hooks/exhaustive-deps
  )

  const processing = docs?.some((d) => d.status === 'uploaded' || d.status === 'processing') ?? false
  useEffect(() => {
    if (!processing) return
    const t = setInterval(load, 3000)
    // the coverage check finishes just after the document turns live: read it once more
    return () => {
      clearInterval(t)
      setTimeout(() => api.getCoverage(slug, token).then(setCoverage).catch(fail), 4000)
    }
  }, [processing, slug, token]) // eslint-disable-line react-hooks/exhaustive-deps

  async function archive(doc: HotelDocument) {
    setArchiving(true)
    setError(null)
    setNotice(null)
    try {
      await api.archiveDocument(slug, token, doc.id)
      setNotice(`${doc.filename} v${doc.version} is archived. The guest agent no longer answers from it; the coverage check runs again.`)
      setConfirmArchive(null)
      load()
    } catch (e) {
      fail(e)
    } finally {
      setArchiving(false)
    }
  }

  async function upload(file: File) {
    setUploading(true)
    setError(null)
    setNotice(null)
    try {
      const r = await api.uploadDocument(slug, token, file)
      setNotice(
        r.duplicate
          ? 'This exact file is already live, so it was skipped.'
          : `Uploaded ${file.name}. Reading the PDF and the coverage check take about a minute; this list updates by itself.`,
      )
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
  const archiveControl = (d: HotelDocument) =>
    confirmArchive === d.id ? (
      <span className="flex items-center justify-end gap-1">
        <Button size="sm" variant="outline" disabled={archiving} onClick={() => void archive(d)}>
          {archiving ? 'Archiving…' : 'Yes, archive'}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setConfirmArchive(null)}>
          Keep
        </Button>
      </span>
    ) : (
      <Button size="sm" variant="ghost" onClick={() => setConfirmArchive(d.id)} aria-label={`Archive ${d.filename} version ${d.version}`}>
        Archive
      </Button>
    )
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
          {notice && <p className="text-sm text-success-ink">{notice}</p>}
          <ErrorBox error={error} />
          {!docs && <Loading />}
          {docs?.length === 0 && <Empty>No documents yet.</Empty>}
          {docs && docs.length > 0 && (
            <ul className="divide-y divide-line rounded-lg border border-line sm:hidden">
              {docs.map((d) => (
                <li key={d.id} className="flex flex-col gap-1 p-3 text-sm">
                  <div className="flex items-start justify-between gap-2">
                    <span className="min-w-0 break-words font-medium">{d.filename}</span>
                    <DocStatusBadge status={d.status} />
                  </div>
                  <span className="text-xs text-muted">
                    {d.kind === 'manager_faq' ? 'Manager FAQ' : 'Policy PDF'}, v{d.version}
                    {d.page_count != null && `, ${plural(d.page_count, 'page')}`}, {formatDateTime(d.uploaded_at, timezone)}
                  </span>
                  {d.error && <p className="text-xs text-error-ink">{d.error}</p>}
                  {d.status === 'ready' && <div className="flex justify-end">{archiveControl(d)}</div>}
                </li>
              ))}
            </ul>
          )}
          {docs && docs.length > 0 && (
            <Table className="max-sm:hidden">
              <thead>
                <tr>
                  <Th>File</Th>
                  <Th>Kind</Th>
                  <Th>Version</Th>
                  <Th>Status</Th>
                  <Th>Uploaded</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id}>
                    <Td>
                      {d.filename}
                      {d.page_count != null && <span className="num block text-xs text-muted">{plural(d.page_count, 'page')}</span>}
                      {d.error && <p className="text-xs text-error-ink">{d.error}</p>}
                    </Td>
                    <Td>{d.kind === 'manager_faq' ? 'Manager FAQ' : 'Policy PDF'}</Td>
                    <Td>v{d.version}</Td>
                    <Td>
                      <DocStatusBadge status={d.status} />
                    </Td>
                    <Td className="whitespace-nowrap">{formatDateTime(d.uploaded_at, timezone)}</Td>
                    <Td className="whitespace-nowrap text-right">
                      {d.status === 'ready' && archiveControl(d)}
                    </Td>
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
          {processing && <p className="text-sm text-ink">A document is processing; results update when it's ready.</p>}
          {!coverage && <Loading />}
          {coverage?.length === 0 &&
            (processing ? (
              <p className="flex items-center gap-2 text-sm text-muted">
                <Spinner className="size-4" /> Checking…
              </p>
            ) : (
              <Empty>
                {docs?.some((d) => d.status === 'ready')
                  ? "The coverage check hasn't run for this document yet. It runs when you upload a new PDF."
                  : 'Upload a policy PDF to run the coverage check.'}
              </Empty>
            ))}
          {missing.length > 0 && (
            <div className="rounded-lg border border-primary bg-primary-soft p-3">
              <p className="mb-2 flex items-center gap-2 font-medium text-accent-ink">
                <AlertTriangle className="size-4" /> Missing info ({missing.length})
              </p>
              <p className="mb-3 text-sm text-accent-ink">Your document doesn't answer these. Write a short answer and the guest agent will use it.</p>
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
                  {c.status === 'covered' && <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success-ink" />}
                  {c.status === 'answered' && <MessageSquareText className="mt-0.5 size-4 shrink-0 text-ink" />}
                  {c.status === 'missing' && <AlertTriangle className="mt-0.5 size-4 shrink-0 text-accent-ink" />}
                  <span>
                    {c.question} <span className="text-xs text-muted">({c.status})</span>
                    {c.manager_answer && <span className="block text-xs text-muted">“{c.manager_answer}”</span>}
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

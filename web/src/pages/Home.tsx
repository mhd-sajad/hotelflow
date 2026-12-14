/** Homepage `/` (SPEC §11): product intro, listed hotels, "Create your hotel". */
import { Building2, MessageSquare, ShieldCheck, Sparkles } from 'lucide-react'
import { Link } from 'react-router'
import { api } from '@/api'
import { MockBanner } from '@/components/MockBanner'
import { buttonVariants } from '@/components/ui/button-variants'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ErrorBox, Loading } from '@/components/ui/feedback'
import { useAsync } from '@/lib/useAsync'

const FEATURES = [
  { icon: MessageSquare, title: 'Books, changes, cancels', text: 'Guests chat in their own language; every booking is read back and saved only after a yes.' },
  { icon: Sparkles, title: 'Answers from your policies', text: 'Upload your policy PDF; answers name the section, and gaps are flagged for you to fill.' },
  { icon: ShieldCheck, title: 'Your data stays yours', text: 'Each hotel is isolated in the database; staff see summaries, alerts and a live room grid.' },
]

export function Home() {
  const { data: hotels, error, loading } = useAsync(() => api.listHotels(), [])
  return (
    <div className="min-h-dvh">
      <MockBanner />
      <header className="mx-auto flex max-w-5xl items-center justify-between p-4">
        <span className="flex items-center gap-2 font-bold">
          <Building2 className="size-5 text-brand-600" /> HotelFlow AI
        </span>
        <Link to="/signup" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
          Create your hotel
        </Link>
      </header>
      <main className="mx-auto max-w-5xl px-4 pb-16">
        <section className="py-12 text-center">
          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">An AI receptionist for every hotel</h1>
          <p className="mx-auto mt-4 max-w-2xl text-lg text-slate-600">
            Your own guest chat page that books rooms, answers policy questions and hands off to your team when needed. Set up in under 10 minutes.
          </p>
          <Link to="/signup" className={buttonVariants({ size: 'lg', className: 'mt-6' })}>
            Create your hotel
          </Link>
        </section>
        <section className="grid gap-4 sm:grid-cols-3">
          {FEATURES.map((f) => (
            <Card key={f.title}>
              <CardHeader>
                <f.icon className="size-5 text-brand-600" />
                <CardTitle>{f.title}</CardTitle>
              </CardHeader>
              <CardContent className="text-sm text-slate-600">{f.text}</CardContent>
            </Card>
          ))}
        </section>
        <section className="mt-12">
          <h2 className="mb-4 text-xl font-semibold">Hotels on HotelFlow</h2>
          {loading && <Loading />}
          <ErrorBox error={error} />
          <div className="grid gap-4 sm:grid-cols-2">
            {hotels?.map((h) => (
              <Card key={h.slug}>
                <CardHeader>
                  <CardTitle>{h.name}</CardTitle>
                  <CardDescription>{h.city_or_type}</CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-3">
                  <p className="text-sm text-slate-600">{h.tagline}</p>
                  <div className="flex gap-2">
                    <Link to={`/${h.slug}`} className={buttonVariants({ size: 'sm' })}>
                      Chat with reception
                    </Link>
                    <Link to={`/${h.slug}/manager`} className={buttonVariants({ variant: 'ghost', size: 'sm' })}>
                      Manager portal
                    </Link>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>
      </main>
    </div>
  )
}

import { Link } from 'react-router'
import { buttonVariants } from '@/components/ui/button-variants'

export function NotFound({ what = 'page' }: { what?: string }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-3 p-6 text-center">
      <h1 className="text-2xl font-bold">We couldn't find that {what}</h1>
      <p className="text-slate-600">Check the link, or see the hotels on HotelFlow.</p>
      <Link to="/" className={buttonVariants()}>
        Go to the homepage
      </Link>
    </main>
  )
}

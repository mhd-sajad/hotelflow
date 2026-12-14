import { cva } from 'class-variance-authority'

// shadcn/ui Button variants on the HotelFlow tokens. Marigold is for the one primary action
// on a screen; everything else is outline or ghost.
export const buttonVariants = cva(
  'inline-flex cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-semibold transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        default: 'bg-primary text-on-primary shadow-sm hover:bg-primary-hover',
        secondary: 'bg-surface-2 text-ink hover:bg-line',
        outline: 'border border-line-strong bg-surface text-ink hover:bg-surface-2',
        ghost: 'text-ink hover:bg-surface-2',
        destructive: 'bg-error text-on-error hover:opacity-90',
        link: 'text-accent-ink underline underline-offset-4 hover:decoration-2',
      },
      size: {
        default: 'h-10 px-4',
        sm: 'h-8 rounded-md px-3 text-xs',
        lg: 'h-11 px-6 text-base',
        icon: 'size-10',
      },
    },
    defaultVariants: { variant: 'default', size: 'default' },
  },
)

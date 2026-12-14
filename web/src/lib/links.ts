/** Public link of a hotel's guest page. */
export function guestUrl(slug: string): string {
  return `${window.location.origin}/${slug}`
}

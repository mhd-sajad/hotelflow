import QRCode from 'qrcode'
import { Download } from 'lucide-react'
import { useEffect, useState } from 'react'
import { buttonVariants } from '@/components/ui/button-variants'

/** The hotel's guest link as a QR code, with a PNG download (SPEC §2.1). */
export function QrCode({ url, filename, size = 160 }: { url: string; filename: string; size?: number }) {
  const [src, setSrc] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    QRCode.toDataURL(url, { width: size * 2, margin: 1 }).then((d) => live && setSrc(d))
    return () => {
      live = false
    }
  }, [url, size])
  return (
    <div className="flex flex-col items-center gap-2">
      {src ? <img src={src} alt={`QR code for ${url}`} width={size} height={size} /> : <div style={{ width: size, height: size }} className="animate-pulse rounded bg-surface-2" />}
      {src && (
        <a href={src} download={filename} className={buttonVariants({ variant: 'outline', size: 'sm' })}>
          <Download /> Download QR
        </a>
      )}
    </div>
  )
}

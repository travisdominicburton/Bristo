import { Download } from 'lucide-react'

export default function DownloadButton({ href, format }) {
  return (
    <a href={href} download className="btn-primary animate-enter">
      <Download size={20} aria-hidden="true" />
      Download {format.toUpperCase()}
    </a>
  )
}

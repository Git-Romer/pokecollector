import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

// Release bodies are remote content, not application HTML. No raw HTML, embeds or images.
export default function ReleaseMarkdown({ children }) {
  return <div className="space-y-3 text-sm text-text-secondary leading-relaxed [&_h1]:font-bold [&_h2]:font-bold [&_h3]:font-semibold [&_h4]:font-semibold [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_li]:my-1 [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-bg-surface [&_pre]:p-3 [&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml allowedElements={['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'a', 'strong', 'em', 'code', 'pre', 'blockquote', 'hr', 'br']}
      components={{ a: ({ href, children }) => href ? <a href={href} target="_blank" rel="noopener noreferrer" className="text-brand-primary hover:underline">{children}</a> : <span>{children}</span> }}>
      {children}
    </Markdown>
  </div>
}

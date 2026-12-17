import ReactMarkdown from 'react-markdown'

const SAFE_LINK = /^(?:https?:|mailto:)/i

/**
 * Nota en markdown, sin HTML crudo: no se usa `rehype-raw`, así que `<script>` o `<img onerror>`
 * salen como texto. Las imágenes se quitan (cargarlas avisaría a un tercero de que el analista
 * abrió la nota) y los enlaces solo admiten http, https y mailto.
 */
export function Markdown({ children }: { children: string }) {
  return (
    <div className="space-y-s2 text-14 [&_code]:rounded-sm [&_code]:bg-panel-2 [&_code]:px-1 [&_code]:font-mono [&_h1]:text-16 [&_h1]:font-semibold [&_h2]:text-14 [&_h2]:font-semibold [&_h3]:text-14 [&_h3]:font-semibold [&_ol]:list-decimal [&_ol]:pl-s4 [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:bg-panel-2 [&_pre]:p-s2 [&_ul]:list-disc [&_ul]:pl-s4 [&_blockquote]:rounded-md [&_blockquote]:bg-panel-2 [&_blockquote]:px-s3 [&_blockquote]:py-s2 [&_blockquote]:italic">
      <ReactMarkdown
        disallowedElements={['img']}
        unwrapDisallowed
        components={{
          a: ({ href, children: c }) =>
            href && SAFE_LINK.test(href) ? (
              <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-accent underline">
                {c}
              </a>
            ) : (
              <span>{c}</span>
            ),
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  )
}

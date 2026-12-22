import Markdown from "react-markdown"
import remarkBreaks from "remark-breaks"
import remarkGfm from "remark-gfm"

/** An agent's reply. HTML in it stays text, and pictures are not loaded: their address could carry data away. */
export function Reply({ text }: { text: string }) {
  return (
    <div className="reply min-w-0 wrap-break-word">
      <Markdown
        remarkPlugins={[remarkGfm, remarkBreaks]}
        components={{
          a: ({ href, children }) => (
            <a href={href} title={href} target="_blank" rel="noreferrer">
              {children}
            </a>
          ),
          img: ({ alt, src }) => <span>{alt || String(src ?? "")}</span>,
        }}
      >
        {text}
      </Markdown>
    </div>
  )
}

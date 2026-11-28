'use client'

import { StreamLanguage, type StringStream, syntaxHighlighting, HighlightStyle } from '@codemirror/language'
import { EditorView } from '@codemirror/view'
import { tags } from '@lezer/highlight'
import CodeMirror from '@uiw/react-codemirror'

const keywords = /^(pragma|solidity|contract|interface|library|mapping|public|private|internal|external|payable|view|pure|returns|return|constructor|function|modifier|event|emit|import|from|as|error|struct|enum|constant|immutable|virtual|override|memory|storage|calldata|if|else|for|while|revert|require|assert|new|delete|unchecked|using|is)\b/
const types = /^(address|bool|string|bytes[0-9]*|u?int[0-9]*|u?fixed[0-9x]*)\b/

const solidity = StreamLanguage.define({
  startState: () => ({ inComment: false, afterFunction: false }),
  token(stream: StringStream, state) {
    if (state.inComment) {
      if (stream.skipTo('*/')) { stream.match('*/'); state.inComment = false }
      else stream.skipToEnd()
      return 'comment'
    }
    if (stream.eatSpace()) return null
    if (stream.match('//')) { stream.skipToEnd(); return 'comment' }
    if (stream.match('/*')) { state.inComment = true; return 'comment' }
    if (stream.match(/^(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')/)) return 'string'
    if (stream.match(/^(?:0[xX][0-9a-fA-F]+|[0-9][0-9_]*(?:\.[0-9_]+)?)/)) return 'number'
    if (stream.match(types)) return 'typeName'
    if (stream.match(keywords)) {
      state.afterFunction = stream.current() === 'function'
      return 'keyword'
    }
    if (stream.match(/^(?:msg|block|tx|true|false)\b/)) return 'atom'
    if (stream.match(/^[A-Za-z_$][\w$]*/)) {
      const name = state.afterFunction ? 'variableName' : null
      state.afterFunction = false
      return name
    }
    stream.next()
    return null
  },
})

const highlightStyle = HighlightStyle.define([
  { tag: tags.keyword, color: '#c99bef' },
  { tag: tags.typeName, color: '#9fd9e6' },
  { tag: tags.variableName, color: '#c4dcb8' },
  { tag: tags.atom, color: '#91b7e8' },
  { tag: tags.number, color: '#cbdcb8' },
  { tag: tags.string, color: '#b4d6a7' },
  { tag: tags.comment, color: '#8897a2' },
])

const editorTheme = EditorView.theme({
  '&': { backgroundColor: 'var(--editor)', color: '#e7ebef' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': { fontFamily: 'var(--mono)', lineHeight: '1.66' },
  '.cm-content': { padding: '16px 0 28px', caretColor: 'var(--mint)' },
  '.cm-line': { padding: '0 12px 0 13px' },
  '.cm-gutters': { background: 'var(--gutter)', color: '#8c969e', border: 'none' },
  '.cm-lineNumbers .cm-gutterElement': { padding: '0 21px 0 20px', minWidth: '58px' },
  '.cm-activeLine': { backgroundColor: '#ffffff04' },
  '.cm-activeLineGutter': { color: '#b9c4ca', backgroundColor: '#222b33' },
  '.cm-selectionBackground': { backgroundColor: '#2d504f !important' },
  '.cm-cursor': { borderLeftColor: 'var(--mint)' },
}, { dark: true })

const extensions = [
  solidity, editorTheme, syntaxHighlighting(highlightStyle),
  EditorView.contentAttributes.of({ 'aria-label': 'Kode sumber Solidity', spellcheck: 'false' }),
]

export function SolidityEditor({ value, onChange, readOnly }: {
  value: string; onChange: (value: string) => void; readOnly: boolean;
}) {
  return <CodeMirror value={value} onChange={onChange} readOnly={readOnly} theme="none"
    aria-label="Editor Solidity" extensions={extensions}
    height="100%" className="code-editor"
    basicSetup={{ foldGutter: false, highlightActiveLine: !readOnly, highlightActiveLineGutter: !readOnly,
      autocompletion: false, closeBrackets: false, highlightSelectionMatches: false, indentOnInput: false }} />
}

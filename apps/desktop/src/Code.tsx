import { useLayoutEffect, useRef } from "react";
import { EditorView } from "@codemirror/view";
import { EditorState } from "@codemirror/state";
import { python } from "@codemirror/lang-python";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { tags } from "@lezer/highlight";
const styling = HighlightStyle.define([
  { tag: tags.keyword, class: "code-keyword" },
  { tag: [tags.number, tags.string], class: "code-literal" },
  { tag: tags.comment, class: "code-comment" },
]);
export default function Code({
  source,
  label,
}: {
  source: string;
  label: string;
}) {
  const parent = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!parent.current) return;
    const view = new EditorView({
      parent: parent.current,
      state: EditorState.create({
        doc: source,
        extensions: [
          python(),
          syntaxHighlighting(styling),
          EditorState.readOnly.of(true),
          EditorView.editable.of(false),
          EditorView.contentAttributes.of({
            role: "textbox",
            "aria-label": label,
            tabindex: "0",
          }),
        ],
      }),
    });
    return () => view.destroy();
  }, [source, label]);
  return <div className="code-mount" ref={parent} />;
}

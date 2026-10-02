import Editor from "@/components/Editor";
import "@/app/editor.css";

export default async function EditPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <Editor clipId={Number(id)} />;
}

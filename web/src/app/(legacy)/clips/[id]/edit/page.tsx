import Editor from "@/components/Editor";
import { requireUser } from "@/lib/session";
import "@/app/editor.css";

export default async function EditPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireUser(`/fr/app/clips/${id}/edit`, "fr");
  return <Editor clipId={Number(id)} />;
}

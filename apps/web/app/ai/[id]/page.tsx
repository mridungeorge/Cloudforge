import { AiEditor } from "@/components/ai/AiEditor";

export default async function AiProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <AiEditor projectId={id} />;
}

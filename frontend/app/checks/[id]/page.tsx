import { CheckDetailPage } from "@/features/checks/check-detail";

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CheckDetailPage id={decodeURIComponent(id)} />;
}

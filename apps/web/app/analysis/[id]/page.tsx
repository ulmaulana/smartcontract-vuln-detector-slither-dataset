import { AnalysisWorkspace } from '@/components/analysis-workspace'
export const metadata = { title: 'Hasil Analisis' }
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return <AnalysisWorkspace key={id} analysisId={id} />
}

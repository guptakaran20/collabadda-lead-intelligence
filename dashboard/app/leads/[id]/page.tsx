"use client";
import { use } from "react";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { LeadDetailView } from "@/components/LeadDetail";

export default function LeadPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <div>
      <Link href="/leads" className="eyebrow mb-5 inline-flex items-center gap-2 hover:!text-fg"><ArrowLeft size={12} /> All leads</Link>
      <LeadDetailView id={id} />
    </div>
  );
}

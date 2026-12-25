"use client";

import { useRouter } from "next/navigation";
import { AuthGate } from "@/components/AuthGate";
import { Navbar } from "@/components/Navbar";

export default function SignInPage() {
  const router = useRouter();

  return (
    <div className="min-h-screen bg-bg pb-24 lg:pb-0 lg:pl-[228px]">
      <Navbar user={null} onSignOut={() => {}} />
      <main className="px-4 py-8">
        <AuthGate onSuccess={() => router.push("/clips")} />
      </main>
    </div>
  );
}

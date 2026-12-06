import { FileQuestion } from "lucide-react";
import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <EmptyState
      icon={FileQuestion}
      title="Page not found"
      action={
        <Button asChild variant="outline">
          <Link href="/">Back to the overview</Link>
        </Button>
      }
    >
      There is nothing at this address.
    </EmptyState>
  );
}

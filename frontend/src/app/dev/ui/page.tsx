"use client";

import { Check, MessageSquare, MoreHorizontal, Plus, X } from "lucide-react";
import { toast } from "sonner";

import { ThemeSwitcher } from "@/components/theme-switcher";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

/**
 * Design-system preview (Phase 6.5, commit 1). Not linked from the app; open /dev/ui
 * to check every component and token in light and dark.
 */
export default function UiPreview() {
  return (
    <TooltipProvider>
      <main className="mx-auto flex w-full max-w-4xl flex-col gap-10 px-8 py-10">
        <header className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Design system</h1>
            <p className="mt-1 text-muted-foreground">Tokens and components in the active theme.</p>
          </div>
          <ThemeSwitcher />
        </header>

        <Section title="Buttons">
          <Button variant="brand"><Plus />New review</Button>
          <Button variant="primary">Approve</Button>
          <Button>Send back</Button>
          <Button variant="ghost">Reject</Button>
          <Button variant="danger">Delete</Button>
          <Button size="sm"><MessageSquare />Ask</Button>
          <Button size="icon" variant="ghost" aria-label="More"><MoreHorizontal /></Button>
        </Section>

        <Section title="Status and findings">
          <Badge tone="review" dot>Needs you</Badge>
          <Badge tone="running" dot>Checking</Badge>
          <Badge tone="supported" dot>Approved</Badge>
          <Badge tone="contradicted" dot>Rejected</Badge>
          <Badge tone="neutral" dot>Failed</Badge>
          <Badge tone="supported"><Check className="size-3" />Supported</Badge>
          <Badge tone="contradicted"><X className="size-3" />Contradicted</Badge>
          <Badge tone="review">Needs review</Badge>
          <Badge tone="style">Style</Badge>
          <Badge tone="grammar">Grammar</Badge>
        </Section>

        <Section title="Article text">
          <p className="max-w-2xl font-serif text-[19px] leading-[1.8] text-article">
            <span className="border-b-2 border-supported-line">Vitamin D supplementation reduces the risk of acute respiratory infections.</span>{" "}
            <span className="rounded-sm border-b-2 border-contradicted-line bg-contradicted-bg">Daily doses of 10,000 IU are recommended for all adults.</span>{" "}
            <span className="border-b-2 border-dotted border-style-line">This is an exciting result.</span>{" "}
            <span className="border-b-2 border-review-line">Exercise has no effect on bone density.</span>{" "}
            <span className="border-b-2 border-dotted border-grammar-line">Their are two studys.</span>
          </p>
        </Section>

        <Section title="Inputs">
          <Input placeholder="Search" className="max-w-xs" />
          <Textarea placeholder="Paste a draft" rows={3} className="max-w-md" />
        </Section>

        <Section title="Overlays">
          <Dialog>
            <DialogTrigger asChild><Button>Open dialog</Button></DialogTrigger>
            <DialogContent>
              <DialogTitle>Approve this article?</DialogTitle>
              <DialogDescription>2 items are still open.</DialogDescription>
              <DialogFooter>
                <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
                <DialogClose asChild><Button variant="primary">Approve</Button></DialogClose>
              </DialogFooter>
            </DialogContent>
          </Dialog>
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button>Open menu</Button></DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuItem>Add to send-back notes</DropdownMenuItem>
              <DropdownMenuItem>Copy</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <Tooltip>
            <TooltipTrigger asChild><Button>Hover me</Button></TooltipTrigger>
            <TooltipContent>Sentence 5</TooltipContent>
          </Tooltip>
          <Button onClick={() => toast.success("Sent back to the writer")}>Show toast</Button>
        </Section>

        <Section title="Tabs and loading">
          <div className="w-96 rounded-xl border border-border bg-surface">
            <Tabs defaultValue="issues">
              <TabsList>
                <TabsTrigger value="issues">Issues</TabsTrigger>
                <TabsTrigger value="assistant">Assistant</TabsTrigger>
                <TabsTrigger value="history">History</TabsTrigger>
              </TabsList>
              <TabsContent value="issues" className="flex flex-col gap-2 p-5">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-1/2" />
                <Skeleton className="h-4 w-2/3" />
              </TabsContent>
              <TabsContent value="assistant" className="p-5 text-muted-foreground">Chat goes here.</TabsContent>
              <TabsContent value="history" className="p-5 text-muted-foreground">Timeline goes here.</TabsContent>
            </Tabs>
          </div>
        </Section>
      </main>
    </TooltipProvider>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{title}</h2>
      <div className="flex flex-wrap items-center gap-3">{children}</div>
    </section>
  );
}

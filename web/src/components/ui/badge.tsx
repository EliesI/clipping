import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "@/lib/utils"
import { Slot } from "radix-ui"

const badgeVariants = cva(
  "inline-flex w-fit shrink-0 items-center justify-center gap-1 overflow-hidden rounded-full border border-transparent px-2 py-0.5 text-xs font-medium whitespace-nowrap transition-[color,box-shadow] focus-visible:border-focus focus-visible:ring-2 focus-visible:ring-focus focus-visible:ring-offset-2 focus-visible:ring-offset-canvas aria-invalid:border-danger-ink aria-invalid:ring-danger-ink/30 [&>svg]:pointer-events-none [&>svg]:size-3",
  {
    variants: {
      variant: {
        default: "bg-accent text-white [a&]:hover:bg-accent-hover",
        secondary:
          "bg-surface-raised text-ink [a&]:hover:bg-border",
        destructive:
          "bg-danger-solid text-white focus-visible:ring-danger-ink/30 [a&]:hover:bg-danger-solid/90",
        outline:
          "border-border text-ink [a&]:hover:bg-surface-raised [a&]:hover:text-ink",
        ghost: "[a&]:hover:bg-surface-raised [a&]:hover:text-ink",
        link: "text-accent-ink underline-offset-4 [a&]:hover:underline",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
)

function Badge({
  className,
  variant = "default",
  asChild = false,
  ...props
}: React.ComponentProps<"span"> &
  VariantProps<typeof badgeVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot.Root : "span"

  return (
    <Comp
      data-slot="badge"
      data-variant={variant}
      className={cn(badgeVariants({ variant }), className)}
      {...props}
    />
  )
}

export { Badge, badgeVariants }

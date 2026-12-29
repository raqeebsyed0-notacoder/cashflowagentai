import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "../../lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground shadow-sm",
        destructive:
          "bg-destructive text-destructive-foreground shadow-sm hover:bg-destructive/80",
        outline:
          "border border-input bg-background shadow-sm hover:bg-accent hover:text-accent-foreground",
        secondary:
          "bg-secondary text-secondary-foreground shadow-sm hover:bg-secondary/80",
        ghost: "hover:bg-accent hover:text-accent-foreground",
        link: "text-primary underline-offset-4 hover:underline",
        hero:
          "rounded-full bg-[#00C46A] px-8 py-3.5 text-[14px] font-semibold text-white shadow-[0_0_40px_rgba(0,196,106,0.45)] transition-all duration-300 hover:bg-[#00D973] hover:shadow-[0_0_60px_rgba(0,196,106,0.65)] hover:scale-[1.03] active:scale-[0.98]",
        heroSecondary:
          "rounded-full border border-white/20 bg-white/5 px-8 py-3.5 text-[14px] font-medium text-white/90 backdrop-blur-md transition-all duration-300 hover:bg-white/10 hover:border-white/35 hover:scale-[1.03] active:scale-[0.98]",
        signIn:
          "rounded-full bg-white/10 px-5 py-2 text-[13px] font-medium text-white backdrop-blur-md border border-white/20 hover:bg-white/20 transition-all duration-200",
        viewDemo:
          "rounded-full bg-white/10 px-5 py-2.5 text-[13px] font-medium text-white backdrop-blur-md border border-white/20 hover:bg-white/20 transition-all duration-200",
      },
      size: {
        default: "h-9 px-4 py-2",
        sm: "h-8 rounded-md px-3 text-xs",
        lg: "h-10 px-6",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return (
      <Comp
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        {...props}
      />
    );
  },
);
Button.displayName = "Button";

export { Button, buttonVariants };
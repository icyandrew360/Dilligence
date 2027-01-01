import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import {
  Button,
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  ToastProvider,
  useToast,
} from '@/components/ui';

function ToastTrigger() {
  const { toast } = useToast();
  return (
    <Button
      onClick={() =>
        toast({
          title: 'Issuer history recorded',
          description: 'Transitioned effective 2024-06-01',
          tone: 'success',
          durationMs: 0,
        })
      }
    >
      Trigger Toast
    </Button>
  );
}

function SheetDemo() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button onClick={() => setOpen(true)}>Open Drawer</Button>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent>
          <SheetHeader>
            <SheetTitle>Curate Issuer</SheetTitle>
            <SheetDescription>Create a new Security Master issuer record.</SheetDescription>
          </SheetHeader>
          <SheetBody>Drawer Body Content</SheetBody>
        </SheetContent>
      </Sheet>
    </>
  );
}

describe('FE-03: Base UI Primitives', () => {
  it('renders and dismisses toasts via ToastProvider & useToast', async () => {
    const user = userEvent.setup();

    render(
      <ToastProvider>
        <ToastTrigger />
      </ToastProvider>,
    );

    await user.click(screen.getByRole('button', { name: 'Trigger Toast' }));
    expect(screen.getByRole('status')).toHaveTextContent('Issuer history recorded');

    await user.click(
      screen.getByRole('button', { name: 'Dismiss notification: Issuer history recorded' }),
    );
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('switches tabs and opens/closes Sheet drawer', async () => {
    const user = userEvent.setup();

    render(
      <div>
        <Tabs defaultValue="history">
          <TabsList>
            <TabsTrigger value="history">History</TabsTrigger>
            <TabsTrigger value="instruments">Instruments</TabsTrigger>
          </TabsList>
          <TabsContent value="history">History Panel</TabsContent>
          <TabsContent value="instruments">Instruments Panel</TabsContent>
        </Tabs>
        <SheetDemo />
      </div>,
    );

    expect(screen.getByText('History Panel')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Instruments' }));
    expect(screen.getByText('Instruments Panel')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Open Drawer' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('Drawer Body Content')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Close drawer' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

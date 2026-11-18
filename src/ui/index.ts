// Mithril design system — import new UI building blocks from '@/ui'.
export { cn } from './lib/cn';

export { Avatar } from './primitives/Avatar';
export { Badge, StatusBadge, type BadgeProps, type ProjectStatus } from './primitives/Badge';
export { Button, IconButton, buttonVariants, type ButtonProps } from './primitives/Button';
export { Card, type CardProps } from './primitives/Card';
export { Checkbox } from './primitives/Checkbox';
export { Collapse } from './primitives/Collapse';
export { ConfirmDialog } from './primitives/ConfirmDialog';
export { Dialog, DialogClose, DialogContent, DialogDescription, DialogReveal, DialogTitle, DialogTrigger, noLayoutCrossfade, useDialogShared } from './primitives/Dialog';
export { Field, Input, Textarea, useFieldProps } from './primitives/Field';
export { FilterTabs, type FilterItem } from './primitives/FilterTabs';
export { MediaCard } from './primitives/MediaCard';
export { NativeSelect } from './primitives/NativeSelect';
export { NumberStepper } from './primitives/NumberStepper';
export { Menu, MenuCheckboxItem, MenuContent, MenuGroup, MenuItem, MenuLabel, MenuRadioGroup, MenuRadioItem, MenuSeparator, MenuTrigger } from './primitives/Menu';
export { ProgressBar } from './primitives/ProgressBar';
export { SectionHeader } from './primitives/SectionHeader';
export { SegmentedControl, type SegmentOption } from './primitives/SegmentedControl';
export { Select, type SelectGroup, type SelectOption } from './primitives/Select';
export { Skeleton } from './primitives/Skeleton';
export { Spinner } from './primitives/Spinner';
export { EmptyState, ErrorState } from './primitives/StateMessage';
export { StepIndicator, type Step } from './primitives/StepIndicator';

export { Aurora } from './effects/Aurora';
export { GlowCard } from './effects/GlowCard';
export { Magnet } from './effects/Magnet';
export { Spotlight } from './effects/Spotlight';
export { GradientText, ShinyText } from './effects/TextEffects';

export { MotionProvider } from './motion/MotionProvider';
export { Reveal, Stagger, StaggerItem } from './motion/Reveal';
export * from './motion/presets';

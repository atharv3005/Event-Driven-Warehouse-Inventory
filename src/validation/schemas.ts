import { z } from 'zod';
import { ValidationError } from '../domain/errors.js';

export const CreateGodownSchema = z.object({
  name: z.string().trim().min(2, 'Name must be at least 2 characters').max(100),
  location: z.string().trim().min(2, 'Location must be at least 2 characters').max(200),
  capacityKg: z.number().positive('Capacity must be a positive number greater than 0').max(1_000_000_000, 'Capacity exceeds max threshold (1,000,000 MT)'),
});

export type CreateGodownInput = z.infer<typeof CreateGodownSchema>;

export const CreateReceiptSchema = z.object({
  commodity: z.string().trim().min(1, 'Commodity is required').max(50),
  variety: z.string().trim().min(1, 'Variety is required').max(50),
  quantityKg: z.number().positive('Quantity must be greater than 0').max(100_000_000, 'Quantity exceeds max batch limit'),
  supplierId: z.string().trim().min(1, 'Supplier ID is required').max(100),
  vehicleNumber: z.string().trim().min(1, 'Vehicle number is required').max(50),
});

export type CreateReceiptInput = z.infer<typeof CreateReceiptSchema>;

export const CreateDispatchSchema = z.object({
  commodity: z.string().trim().min(1, 'Commodity is required').max(50),
  variety: z.string().trim().min(1, 'Variety is required').max(50),
  quantityKg: z.number().positive('Quantity must be greater than 0').max(100_000_000, 'Quantity exceeds max batch limit'),
  buyerId: z.string().trim().min(1, 'Buyer ID is required').max(100),
  vehicleNumber: z.string().trim().min(1, 'Vehicle number is required').max(50),
});

export type CreateDispatchInput = z.infer<typeof CreateDispatchSchema>;

export const DispatchJobMessageSchema = z.object({
  dispatchId: z.string().min(1),
  godownId: z.string().min(1),
  commodity: z.string().min(1),
  variety: z.string().min(1),
  quantityKg: z.number().positive(),
  buyerId: z.string().min(1),
  vehicleNumber: z.string().min(1),
  timestamp: z.string().datetime({ offset: true }).or(z.string().datetime()),
});

export type DispatchJobMessagePayload = z.infer<typeof DispatchJobMessageSchema>;

export const QueryMovementsSchema = z.object({
  limit: z.coerce.number().int().min(1).max(100).default(50),
  startTime: z.string().datetime().optional(),
  endTime: z.string().datetime().optional(),
  type: z.enum(['RECEIPT', 'GOODS_RECEIPT', 'DISPATCH']).optional(),
});

export type QueryMovementsInput = {
  limit?: number;
  startTime?: string;
  endTime?: string;
  type?: 'RECEIPT' | 'GOODS_RECEIPT' | 'DISPATCH';
};

export const QueryInventorySchema = z.object({
  commodity: z.string().trim().optional(),
  variety: z.string().trim().optional(),
  sku: z.string().trim().optional(),
});

export type QueryInventoryInput = z.infer<typeof QueryInventorySchema>;

/**
 * Validates data against a Zod schema and throws a domain ValidationError on failure
 */
export function validatePayload<T>(schema: z.ZodSchema<T>, data: unknown): T {
  const result = schema.safeParse(data);
  if (!result.success) {
    const errorMessages = result.error.issues
      .map((issue) => `${issue.path.join('.') || 'payload'}: ${issue.message}`)
      .join('; ');
    throw new ValidationError(`Validation failed: ${errorMessages}`, result.error.format());
  }
  return result.data;
}

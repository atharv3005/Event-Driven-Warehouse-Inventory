import {
  CreateGodownSchema,
  CreateReceiptSchema,
  CreateDispatchSchema,
  DispatchJobMessageSchema,
  QueryMovementsSchema,
  validatePayload,
} from '../../src/validation/schemas.js';
import { ValidationError } from '../../src/domain/errors.js';

describe('Validation Schemas Unit Tests', () => {
  describe('CreateGodownSchema', () => {
    it('should validate valid godown input', () => {
      const input = {
        name: 'Central Godown A',
        location: 'Karnal, Haryana',
        capacityKg: 500000,
      };

      const result = validatePayload(CreateGodownSchema, input);
      expect(result).toEqual(input);
    });

    it('should reject negative or zero capacity', () => {
      expect(() => {
        validatePayload(CreateGodownSchema, {
          name: 'Invalid Godown',
          location: 'Delhi',
          capacityKg: 0,
        });
      }).toThrow(ValidationError);

      expect(() => {
        validatePayload(CreateGodownSchema, {
          name: 'Invalid Godown',
          location: 'Delhi',
          capacityKg: -100,
        });
      }).toThrow(ValidationError);
    });

    it('should reject short names or missing fields', () => {
      expect(() => {
        validatePayload(CreateGodownSchema, {
          name: 'A',
          location: 'Delhi',
          capacityKg: 1000,
        });
      }).toThrow(ValidationError);
    });
  });

  describe('CreateReceiptSchema', () => {
    it('should validate valid receipt payload', () => {
      const input = {
        commodity: 'WHEAT',
        variety: 'SHARBATI',
        quantityKg: 25000,
        supplierId: 'SUP-001',
        vehicleNumber: 'PB-01-AB-1234',
      };

      const result = validatePayload(CreateReceiptSchema, input);
      expect(result).toEqual(input);
    });

    it('should reject invalid quantity or empty fields', () => {
      expect(() => {
        validatePayload(CreateReceiptSchema, {
          commodity: '',
          variety: 'SHARBATI',
          quantityKg: 25000,
          supplierId: 'SUP-001',
          vehicleNumber: 'PB-01-AB-1234',
        });
      }).toThrow(ValidationError);

      expect(() => {
        validatePayload(CreateReceiptSchema, {
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 0,
          supplierId: 'SUP-001',
          vehicleNumber: 'PB-01-AB-1234',
        });
      }).toThrow(ValidationError);
    });
  });

  describe('CreateDispatchSchema', () => {
    it('should validate valid dispatch payload', () => {
      const input = {
        commodity: 'RICE',
        variety: 'BASMATI_1121',
        quantityKg: 15000,
        buyerId: 'BUYER-AGRO-77',
        vehicleNumber: 'HR-10-XY-9876',
      };

      const result = validatePayload(CreateDispatchSchema, input);
      expect(result).toEqual(input);
    });

    it('should reject non-positive quantity', () => {
      expect(() => {
        validatePayload(CreateDispatchSchema, {
          commodity: 'RICE',
          variety: 'BASMATI_1121',
          quantityKg: -500,
          buyerId: 'BUYER-AGRO-77',
          vehicleNumber: 'HR-10-XY-9876',
        });
      }).toThrow(ValidationError);
    });
  });

  describe('DispatchJobMessageSchema', () => {
    it('should validate valid SQS dispatch message payload', () => {
      const input = {
        dispatchId: 'DSP-12345678',
        godownId: 'GDN-ALPHA-01',
        commodity: 'MAIZE',
        variety: 'YELLOW_CORN',
        quantityKg: 10000,
        buyerId: 'BUYER-FEED-01',
        vehicleNumber: 'KA-01-EF-4321',
        timestamp: new Date().toISOString(),
      };

      const result = validatePayload(DispatchJobMessageSchema, input);
      expect(result).toEqual(input);
    });
  });

  describe('QueryMovementsSchema', () => {
    it('should parse and coerce valid query params', () => {
      const input = {
        limit: '25',
        type: 'RECEIPT',
      };

      const result = validatePayload(QueryMovementsSchema, input);
      expect(result.limit).toBe(25);
      expect(result.type).toBe('RECEIPT');
    });
  });
});

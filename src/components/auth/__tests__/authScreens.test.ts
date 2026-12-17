import assert from 'node:assert/strict';
import test from 'node:test';

import { ApiError } from '../../../services/apiClient';
import {
  extractVerifyTokenFromSearch,
  formatAuthError,
  getPasswordChecks,
  validateLoginForm,
  validateRegisterForm,
} from '../authValidation';

test('login form validation rejects empty or malformed inputs', () => {
  assert.equal(validateLoginForm('', 'secret'), 'Email address is required.');
  assert.equal(validateLoginForm('not-an-email', 'secret'), 'Enter a valid email address.');
  assert.equal(validateLoginForm('owner@shop.com', ''), 'Password is required.');
  assert.equal(validateLoginForm('owner@shop.com', 'StrongPass1!'), null);
});

test('registration form validation enforces shop name, full name, password policy, and match', () => {
  assert.equal(
    validateRegisterForm({
      shopName: 'A',
      fullName: 'Owner Name',
      email: 'owner@shop.com',
      password: 'Password123!',
      confirmPassword: 'Password123!',
    }),
    'Shop name must be between 2 and 150 characters.'
  );

  assert.equal(
    validateRegisterForm({
      shopName: 'Alpha Spares',
      fullName: 'A',
      email: 'owner@shop.com',
      password: 'Password123!',
      confirmPassword: 'Password123!',
    }),
    'Full name must be between 2 and 120 characters.'
  );

  assert.equal(
    validateRegisterForm({
      shopName: 'Alpha Spares',
      fullName: 'Owner Name',
      email: 'owner@shop.com',
      password: 'short1!',
      confirmPassword: 'short1!',
    }),
    'Password must be at least 10 characters long.'
  );

  assert.equal(
    validateRegisterForm({
      shopName: 'Alpha Spares',
      fullName: 'Owner Name',
      email: 'owner@shop.com',
      password: 'onlyletterslong',
      confirmPassword: 'onlyletterslong',
    }),
    'Password must include at least one letter and one number or symbol.'
  );

  assert.equal(
    validateRegisterForm({
      shopName: 'Alpha Spares',
      fullName: 'Owner Name',
      email: 'owner@shop.com',
      password: 'Password123!',
      confirmPassword: 'Password123?',
    }),
    'Passwords do not match.'
  );

  assert.equal(
    validateRegisterForm({
      shopName: 'Alpha Spares',
      fullName: 'Owner Name',
      email: 'owner@shop.com',
      password: 'Password123!',
      confirmPassword: 'Password123!',
    }),
    null
  );

  const checks = getPasswordChecks('Password123!');
  assert.deepEqual(checks, {
    minLength: true,
    maxLength: true,
    hasLetter: true,
    hasDigitOrSymbol: true,
  });
});

test('verification token extraction and network vs API error formatting', () => {
  assert.equal(extractVerifyTokenFromSearch('?token=abc-123&x=1'), 'abc-123');
  assert.equal(extractVerifyTokenFromSearch(''), '');

  assert.equal(
    formatAuthError(new ApiError(401, 'Invalid email or password.'), 'Fallback'),
    'Invalid email or password.'
  );
  assert.equal(
    formatAuthError(new TypeError('Failed to fetch'), 'Fallback'),
    'Unable to reach the server. Please check your connection and try again.'
  );
});

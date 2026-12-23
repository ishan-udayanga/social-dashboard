// Encrypts the numbers from standard input with DASHBOARD_PASSWORD (PBKDF2 and AES-256-GCM).
import {createCipheriv, pbkdf2Sync, randomBytes} from 'node:crypto';
import {readFileSync} from 'node:fs';

const iterations = 1000000, salt = randomBytes(16), iv = randomBytes(12);
const key = pbkdf2Sync(process.env.DASHBOARD_PASSWORD, salt, iterations, 32, 'sha256');
const cipher = createCipheriv('aes-256-gcm', key, iv);
const data = Buffer.concat([cipher.update(readFileSync(0)), cipher.final(), cipher.getAuthTag()]);
process.stdout.write(JSON.stringify({iterations, salt: salt.toString('base64'), iv: iv.toString('base64'), data: data.toString('base64')}));

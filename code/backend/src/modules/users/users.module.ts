import { Module } from '@nestjs/common';
import { JwtModule } from '@nestjs/jwt';
import { UsersService } from './users.service';
import { UsersController } from './users.controller';
import { AdminUsersController } from './admin-users.controller';
import { MailModule } from '../mail/mail.module';
import { requireSecret } from '../../common/utils/secrets.helper';

@Module({
  imports: [
    MailModule,
    JwtModule.register({
      secret: requireSecret(
        process.env.JWT_SECRET,
        'JWT_SECRET',
        'fallback_secret_key_change_me',
      ),
    }),
  ],
  controllers: [UsersController, AdminUsersController],
  providers: [UsersService],
  exports: [UsersService],
})
export class UsersModule {}

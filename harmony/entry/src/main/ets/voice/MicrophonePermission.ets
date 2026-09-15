// MicrophonePermission.ets —— 麦克风运行时授权（fail closed）。
//
// 只有用户明确授权后才会创建 AudioCapturer；拒绝、异常或空结果一律返回 false，
// 由上层把明确的错误显示给用户，绝不静默降级成“假装在听”。

import abilityAccessCtrl from '@ohos.abilityAccessCtrl'
import type { Permissions } from '@ohos.abilityAccessCtrl'
import { common } from '@kit.AbilityKit'

const MICROPHONE_PERMISSION: Permissions = 'ohos.permission.MICROPHONE'
const PERMISSION_GRANTED: number = 0

export class MicrophonePermission {
  static async ensureGranted(context: common.Context): Promise<boolean> {
    try {
      const manager: abilityAccessCtrl.AtManager = abilityAccessCtrl.createAtManager()
      const result = await manager.requestPermissionsFromUser(context, [MICROPHONE_PERMISSION])
      const codes: Array<number> = result.authResults
      return codes.length > 0 && codes[0] === PERMISSION_GRANTED
    } catch (error) {
      return false
    }
  }
}

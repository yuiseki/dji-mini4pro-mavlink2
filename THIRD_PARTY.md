# Parts of others

| what | where | licence |
|---|---|---|
| MAVLink message definitions, through pymavlink's generator | `src/dji_mini4pro_mavlink2/mavlink_common.py` | MIT (generated code) |
| Gradle wrapper 8.12 | `android/gradlew`, `android/gradlew.bat`, `android/gradle/wrapper/` | Apache License 2.0, https://www.apache.org/licenses/LICENSE-2.0 |
| the list of libraries that must not be stripped, and the order in which the SDK starts, after DJI's sample code | `android/app/build.gradle`, `App.kt`, `Sdk.kt` | MIT, below |

DJI's sample code (https://github.com/dji-sdk/Mobile-SDK-Android-V5):

> The MIT License (MIT)
> Copyright (c) 2022 DJI
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

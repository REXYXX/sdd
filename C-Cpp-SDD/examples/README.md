# 两个独立的参考工程

通用规则在上级目录。这里只演示如何把规则变成可执行检查。两个工程分开构建，不需要 Python、网络或外部测试框架。示例使用 CMake 3.21 及以上版本、C11 与 C++17，项目可保留自己的工具链。

| 工程 | 重点 | 按什么顺序看 |
|---|---|---|
| pack | C 库、C 单测、C++ 调用端 | include/pack.h 公开契约 → tests/consumer.cpp 黑盒 → tests/unit.c 单元 → src/pack.c 实现 |
| quota | C++ 模块、依赖与接口约束、进程级验收 | docs/SPEC.md → docs/DESIGN.md → tests/blackbox.json → tests/contract.cpp → tests/unit.cpp → domain/quota.cpp |

## Windows 快速运行

使用装有 Visual Studio 2022 C++ 工具和 CMake 的 Windows x64 环境。在本目录打开 PowerShell。各脚本默认配置、编译和运行 Debug 与 Release，构建文件写入各工程的 build 目录。

```powershell
.\pack\verify.ps1
.\quota\verify.ps1
```

## 使用已有的 CMake 环境

进入 pack 或 quota 目录，在能调用编译器、cmake 和 ctest 的终端里执行。若切换生成器或工具链，使用新的构建目录。

```text
cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON
cmake --build build --config Debug --parallel
ctest --test-dir build -C Debug --output-on-failure --no-tests=error
```

在最后一条命令后加 `-L UT` 只跑单元测试，`-L BB` 只跑黑盒。在 quota 中还可以加 `-L R05` 按规则筛选。改动测试或源码后先重新构建。

## 怎样检验检查本身

在单独的干净副本里每次引入一个错误，运行预期会失败的检查，核实失败原因后恢复。以下为 Windows x64、MSVC 19.44 下实际检出的示例。两个工程各自的正常版本在 Debug 和 Release 均已验证。

| 试改 | 表现 |
|---|---|
| pack 在容量不足时先改动一个输出字节，再返回 PACK_SPACE | B02 判定输出变化，错误码仍然相等 |
| quota 重放时返回当前余量 | U11_R05 和 B14_R05 失败 |
| quota 拒绝恰好用完的申请 | U04_R02 和 B04_R02 失败 |
| quota 去掉 left 的 noexcept | tests/contract.cpp 编译期断言失败 |
| quota 业务层直接包含 iostream | 配置阶段的头文件检查失败 |
| quota 入口直接链接业务层 | 配置阶段的目标依赖检查失败 |
| quota 只改设计中的一条规则编号 | 配置阶段的规格与设计对应检查失败 |

pack 验证的是同一工具链下的跨语言静态链接，不证明不同版本二进制的兼容性。quota 仅支持单进程顺序输入。包含规则只检查直接书写的 include，规则编号检查只确认关联。其他编译器、实机、并发和性能指标未验证。

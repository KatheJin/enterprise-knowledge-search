import { useSyncExternalStore } from "react"

// English copy is the typed message key. Never pass a document, query or answer here.
export const messages = {
  "Select local TF-IDF without sending another request": [
    "切换到本地 TF-IDF，暂不发送请求",
    "再送せずローカル TF-IDF に切り替える",
  ],
  "indexed · epoch": ["已建索引 · 代次", "索引済み · 世代"],
  "Sign in again with your local access key.": [
    "请重新输入本地访问密钥登录。",
    "ローカルアクセスキーで再度ログインしてください。",
  ],
  "Access is unavailable. Refresh your library to check permissions.": [
    "暂时无法访问，请刷新资料库并检查权限。",
    "アクセスできません。ライブラリを更新して権限を確認してください。",
  ],
  "The request or page is no longer valid. Start a new search.": [
    "请求或页面已失效，请重新搜索。",
    "リクエストまたはページが無効です。再検索してください。",
  ],
  "The service is busy. Wait a moment and try again.": [
    "服务繁忙，请稍后再试。",
    "処理中です。しばらくしてからお試しください。",
  ],
  "The local service is unavailable. Try again.": [
    "本地服务不可用，请重试。",
    "ローカルサービスを利用できません。再試行してください。",
  ],
  Semantic: ["语义检索", "意味検索"],
  "Semantic + BM25": ["语义检索 + BM25", "意味検索 + BM25"],
  "Index out of date. Refresh and publish a current version.": [
    "索引过期，请刷新并发布当前版本。",
    "索引が古くなりました。更新して最新版を公開してください。",
  ],
  "Index unpublished. Ask the operator to publish it.": [
    "索引尚未发布，请联系操作员。",
    "索引は未公開です。管理者に公開を依頼してください。",
  ],
  "Model not configured.": ["未配置模型。", "モデル未設定。"],
  "Required model capability missing.": ["模型缺少必要能力。", "必要なモデル機能がありません。"],
  "Model not installed.": ["未安装模型。", "モデル未導入。"],
  "Model service unavailable or timed out.": [
    "模型服务不可用或超时。",
    "モデルが利用できないかタイムアウトしました。",
  ],
  "Insufficient memory.": ["内存不足。", "メモリ不足です。"],
  "Vector service busy.": ["向量服务繁忙。", "ベクトルサービスは処理中です。"],
  "Processing limit reached.": ["已达到处理上限。", "処理上限に達しました。"],
  "Model response timed out.": ["模型响应超时。", "モデルの応答がタイムアウトしました。"],
  "Request timed out.": ["请求超时。", "リクエストがタイムアウトしました。"],
  "The library changed. Run a fresh comparison.": [
    "资料库已变化，请重新对比。",
    "ライブラリが変わりました。再比較してください。",
  ],
  "Timed out. No automatic retry.": [
    "已超时，不会自动重试。",
    "タイムアウトしました。自動再試行はしません。",
  ],
  "Compare retrieval": ["对比检索", "検索を比較"],
  "Same library, same question, up to eight documents per method.": [
    "同一资料库和问题，每种方法最多显示八份文档。",
    "同じライブラリと質問で各方式最大8件を表示します。",
  ],
  "Comparison question": ["对比问题", "比較する質問"],
  "Search for a topic or phrase…": ["输入主题或短语…", "話題やフレーズを入力…"],
  Right: ["右侧", "右側"],
  Left: ["左侧", "左側"],
  method: ["方法", "方式"],
  "Compare results": ["对比结果", "結果を比較"],
  "Compare ranks, not scores. Search shows each document once. Answers may cite multiple pages.": [
    "请对比排名。检索每份文档显示一次，回答可引用多页。",
    "順位を比較してください。検索結果は各文書1件、回答は複数ページの引用に対応します。",
  ],
  "Semantic retrieval sends authorized passages to the configured local service.": [
    "语义检索会将已授权的段落发送给配置的本地服务。",
    "意味検索では許可された箇所を設定済みのローカルサービスに送信します。",
  ],
  "Stopped waiting. An admitted request may still finish.": [
    "已停止等待，已受理的请求仍可能完成。",
    "待機を終了しました。処理中の操作は完了する場合があります。",
  ],
  "Cancel comparison": ["取消对比", "比較を中止"],
  "All results": ["全部结果", "全結果"],
  "Shared ·": ["共有 ·", "共通 ·"],
  "Left only ·": ["仅左侧 ·", "左のみ ·"],
  "Right only ·": ["仅右侧 ·", "右のみ ·"],
  "One or both methods are unavailable. Comparison metrics are hidden.": [
    "有方法不可用，已隐藏比较指标。",
    "方式を利用できないため比較指標を非表示にしました。",
  ],
  ms: ["毫秒", "ミリ秒"],
  "Method unavailable.": ["方法不可用。", "方式を利用できません。"],
  "No matching documents in this view.": ["此视图无匹配文档。", "該当する文書がありません。"],
  Page: ["页", "ページ"],
  Version: ["版本", "版"],
  "Same rank": ["排名相同", "同順位"],
  "· Right only": ["· 仅右侧", "· 右のみ"],
  "· Left only": ["· 仅左侧", "· 左のみ"],
  "Update v": ["更新 v", "更新 v"],
  Queued: ["排队中", "待機中"],
  "Version changed · reselect": ["版本已变 · 重新选择", "版が変わりました · 再選択"],
  "No text · OCR unavailable": ["无文本 · 无法识别图片", "テキストなし · OCR 利用不可"],
  Failed: ["失败", "失敗"],
  "Unknown · check files": ["结果未知 · 请检查文件", "結果不明 · ファイルを確認"],
  Reattached: ["已重新关联", "再関連付け済み"],
  Unchanged: ["未变更", "変更なし"],
  Updated: ["已更新", "更新済み"],
  Imported: ["已导入", "取り込み済み"],
  "Checking files": ["正在核对文件", "確認中"],
  "Choose up to 32 nonempty files, 4 MiB each and 32 MiB total. Names may contain up to 160 characters.":
    [
      "最多选择 32 个非空文件，每份 4 MiB，总计 32 MiB，文件名最多 160 个字符。",
      "空でないファイルを最大32件、各4 MiB、合計32 MiB、名前は160文字以内で指定してください。",
    ],
  "Choose distinct, valid filenames. Case and Unicode equivalents can refer to the same file.": [
    "请使用不同的有效文件名，大小写或 Unicode 等价形式可能指向同一文件。",
    "重複しない有効な名前を指定してください。大文字小文字やUnicode表記の違いが同一視される場合があります。",
  ],
  Importing: ["正在导入", "取り込み中"],
  "Stopped the queue. Any file already sent may have committed. Review the results below.": [
    "队列已停止。已发送的文件可能已提交，请核对下方结果。",
    "キューを停止しました。送信済みの内容は反映される場合があります。結果を確認してください。",
  ],
  "Building and publishing": ["正在构建并发布", "構築・公開中"],
  "In progress": ["进行中", "実行中"],
  "Build rejected": ["构建被拒绝", "構築拒否"],
  "Published ·": ["已发布 ·", "公開済み ·"],
  "Outcome unknown · refresh before retrying": [
    "结果未知 · 请刷新后重试",
    "結果不明 · 更新して再試行",
  ],
  "Waiting for FTS": ["等待 FTS", "FTS 待機中"],
  "Skipped · verify the current FTS snapshot": [
    "已跳过 · 请核实当前 FTS 快照",
    "スキップ · 現在の FTS を確認",
  ],
  "Link removed. Originals and history were retained.": [
    "关联已移除，原件和历史版本已保留。",
    "関連を解除しました。原本と履歴は保持されます。",
  ],
  "Removal not confirmed. Check the latest file list before trying again.": [
    "未确认移除，请检查最新文件列表后再试。",
    "解除未確認。最新のファイル一覧を確認してください。",
  ],
  "Refresh to check availability.": ["刷新以检查可用状态。", "更新して利用状況を確認。"],
  "Empty library. Import a file before publishing.": [
    "资料库为空，请先导入文件。",
    "公開の前にファイルを取り込んでください。",
  ],
  "Publish FTS to capture all current versions before building BM25.": [
    "请先发布包含全部当前版本的 FTS，再构建 BM25。",
    "現行版を含む FTS を公開してから BM25 を構築してください。",
  ],
  "This snapshot exceeds the BM25 document budget.": [
    "快照超出 BM25 文档预算。",
    "BM25 の文書上限を超えています。",
  ],
  "FTS is ready. Publish BM25 to enable the second search method.": [
    "FTS 已就绪，发布 BM25 即可使用第二种方法。",
    "FTS 準備完了。BM25 を公開すると両方が使えます。",
  ],
  "Both methods are available. Return to search to compare results.": [
    "两种方法均可用，返回搜索即可对比。",
    "両方利用できます。検索に戻ると比較できます。",
  ],
  Published: ["已发布", "公開済み"],
  "Refresh needed": ["需要刷新", "更新が必要"],
  Empty: ["空", "空"],
  "Checking availability": ["检查中", "確認中"],
  "Independent index · epoch": ["独立索引 · 代次", "独立索引 · 世代"],
  "Last action ·": ["最近操作 ·", "直前の操作 ·"],
  Publishing: ["正在发布", "公開中"],
  Publish: ["发布", "公開"],
  "Publish FTS then BM25": ["依次发布 FTS 和 BM25", "FTS、BM25 の順で公開"],
  "Search knowledge base": ["搜索知识库", "ナレッジベースを検索"],
  "Back to library": ["返回资料库", "ライブラリに戻る"],
  "Import files": ["导入文件", "ファイル取り込み"],
  "Choose files": ["选择文件", "ファイル選択"],
  "Checking current versions": ["核对当前版本", "現行版を確認中"],
  "PDF, DOCX, Markdown, HTML, TXT, CSV or XLSX": [
    "PDF、DOCX、Markdown、HTML、TXT、CSV 或 XLSX",
    "PDF、DOCX、Markdown、HTML、TXT、CSV または XLSX",
  ],
  "32 files · 4 MiB each · 32 MiB total": [
    "32 份文件 · 每份 4 MiB · 共 32 MiB",
    "32件 · 各4 MiB · 合計32 MiB",
  ],
  "Matching names update root files. Files from subfolders keep their own identity.": [
    "同名文件会更新根目录文件。子文件夹文件保持独立。",
    "同名ファイルはルートのみ更新します。サブフォルダーのファイルは独立しています。",
  ],
  "selected ·": ["已选 ·", "選択済み ·"],
  processed: ["已处理", "処理済み"],
  "Stopping after the current request…": ["当前请求完成后停止…", "処理中のリクエスト後に停止…"],
  "Cancel queue": ["取消队列", "キューを中止"],
  Import: ["导入", "取り込み"],
  "Import results": ["导入结果", "取り込み結果"],
  Retry: ["重试", "再試行"],
  "accepted ·": ["已接受 ·", "受付済み ·"],
  failed: ["失败", "失敗"],
  "Retry uses the selected bytes. Choose the corrected file again after editing it or if its version changed.":
    [
      "重试使用已选择的内容。编辑后或版本变更时请重新选择文件。",
      "再試行では選択済みの内容を使います。編集や版の変更後は再選択してください。",
    ],
  "Check the file list before selecting these files again. No automatic retry.": [
    "重新选择之前请确认文件列表。不会自动重试。",
    "再選択の前に一覧を確認してください。自動再試行はしません。",
  ],
  "Current files": ["当前文件", "現行ファイル"],
  Refreshing: ["正在刷新", "更新中"],
  "Filter by filename": ["按文件名筛选", "ファイル名で絞り込む"],
  "Refresh files": ["刷新文件", "一覧を更新"],
  "No matching files.": ["无匹配文件。", "該当なし。"],
  "No current files.": ["暂无文件。", "ファイルはありません。"],
  "File restored. Review each index and publish separately.": [
    "已恢复文件，请逐个核对索引并分别发布。",
    "復元しました。各索引を確認して個別に公開してください。",
  ],
  "Restore rejected. Refresh the current version.": [
    "恢复被拒绝，请刷新当前版本。",
    "復元が拒否されました。最新の版を確認してください。",
  ],
  "FTS covered": ["FTS 已覆盖", "FTS 対象"],
  "FTS pending": ["FTS 待处理", "FTS 未反映"],
  "BM25 covered": ["BM25 已覆盖", "BM25 対象"],
  "BM25 unavailable": ["BM25 不可用", "BM25 利用不可"],
  History: ["历史", "履歴"],
  "Remove only this link from": ["仅移除此关联，所在资料库为", "この関連だけを解除しますか。対象"],
  "? The original and history stay stored.": [
    "？原件和历史版本保留。",
    "。原本と履歴は保持されます。",
  ],
  "Keep file": ["保留文件", "ファイルを保持"],
  Removing: ["移除中", "解除中"],
  "Confirm removal": ["确认移除", "解除を確定"],
  Remove: ["移除", "解除"],
  "Subfolder names may be ambiguous. Manage them using their original relative keys.": [
    "子文件夹可能重名，请使用原始相对路径管理。",
    "サブフォルダー名は重複する場合があります。元の相対パスで管理してください。",
  ],
  "Loading files": ["加载文件中", "ファイル読み込み中"],
  "Previous files": ["上一页文件", "前のファイル"],
  "Next files": ["下一页文件", "次のファイル"],
  characters: ["字符", "文字"],
  Pages: ["页码", "ページ"],
  "History unavailable. Check separate access and the current version.": [
    "无法访问历史版本，请检查独立授权和当前版本。",
    "履歴は利用できません。個別権限と現行版を確認してください。",
  ],
  "Checking history": ["正在核对历史", "履歴確認中"],
  "File history": ["文件历史", "ファイル履歴"],
  "Version history ·": ["版本历史 ·", "版の履歴 ·"],
  "Close history": ["关闭历史", "履歴を閉じる"],
  "Up to 20 approved versions. Select the restore source on the left.": [
    "最多显示 20 个获准版本，请在左侧选择恢复来源。",
    "許可された最新20件を表示します。復元元を左側で選択してください。",
  ],
  "Source version": ["来源版本", "復元元"],
  "Compare with": ["对照版本", "比較対象"],
  "Choose version": ["选择版本", "版を選択"],
  "Comparing versions": ["对比版本中", "版を比較中"],
  "Compare versions": ["对比版本", "版を比較"],
  Window: ["当前区间", "表示範囲"],
  "Previous segment": ["上一段", "前の範囲"],
  "Next segment": ["下一段", "次の範囲"],
  "Restore source": ["恢复来源版本", "選択した版を復元"],
  "Restore v": ["将 v", "復元元 v"],
  "over v": ["恢复到当前版本 v", "を現在の v"],
  "as a new file version? This does not roll back an index.": [
    "之上并生成新版本？此操作不会回滚索引。",
    "に重ねて新版を作成しますか。索引は戻りません。",
  ],
  "Keep file version": ["保留当前文件版本", "現行版を保持"],
  "Restoring version": ["正在恢复版本", "復元中"],
  "Outcome unknown. Refresh files before retrying.": [
    "结果未知，请先刷新文件。",
    "結果不明。ファイル一覧を更新してください。",
  ],
  "Confirm restore": ["确认恢复", "復元を確定"],
  "Untitled document": ["无标题文档", "無題の文書"],
  "Knowledge Search": ["知识检索", "ナレッジ検索"],
  "Open your library": ["打开资料库", "ライブラリを開く"],
  "Sign in to search documents on this computer.": [
    "登录后搜索本机文档。",
    "ログインしてこの端末の文書を検索します。",
  ],
  "Local access key": ["本地访问密钥", "ローカルアクセスキー"],
  "Enter your access key": ["输入访问密钥", "アクセスキーを入力"],
  "Signing in…": ["登录中…", "ログイン中…"],
  "Sign in": ["登录", "ログイン"],
  "Local access only": ["仅限本地访问", "ローカル限定"],
  "Search mode": ["搜索模式", "検索モード"],
  "Keyword search": ["关键词搜索", "キーワード検索"],
  "Vector & answers": ["向量与回答", "ベクトルと回答"],
  Compare: ["对比", "比較"],
  "Benchmark corpus": ["评测语料库", "評価コーパス"],
  "Knowledge base": ["知识库", "ナレッジベース"],
  documents: ["份文档", "件の文書"],
  "PostgreSQL full-text search": ["PostgreSQL 全文检索", "PostgreSQL 全文検索"],
  "BM25 keyword ranking": ["BM25 关键词排序", "BM25 キーワード順位"],
  "Search this corpus…": ["在此语料库中搜索…", "この資料を検索…"],
  "Search this corpus": ["搜索当前语料库", "選択中の資料を検索"],
  Search: ["搜索", "検索"],
  Method: ["检索方法", "検索方式"],
  "Full text": ["全文检索", "全文検索"],
  "BM25 · checking": ["BM25 · 检查中", "BM25 · 確認中"],
  "BM25 · unavailable": ["BM25 · 不可用", "BM25 · 利用不可"],
  Language: ["检索语言", "検索言語"],
  "All languages": ["全部语言", "全言語"],
  "English (en)": ["英语 (en)", "英語 (en)"],
  "Per page": ["每页条数", "ページ件数"],
  "Loading…": ["正在加载…", "読み込み中…"],
  "Try a search": ["开始搜索", "検索してみましょう"],
  "Full-text index": ["全文索引", "全文索引"],
  "BM25 index": ["BM25 索引", "BM25 索引"],
  "Indexed documents": ["已索引文档", "索引対象文書"],
  of: ["/", "/"],
  Coverage: ["覆盖范围", "対象範囲"],
  "Index epoch": ["索引代次", "索引の世代"],
  "Empty knowledge base. Import files to begin.": [
    "知识库为空，请先导入文件。",
    "空のナレッジベースです。ファイルを取り込んでください。",
  ],
  "Publish FTS to search current files.": [
    "发布 FTS 后方可搜索当前文件。",
    "現行ファイルを検索するには FTS を公開してください。",
  ],
  "Publish a fresh FTS snapshot before building BM25.": [
    "请先发布最新 FTS 快照，再构建 BM25。",
    "最新の FTS を公開してから BM25 を構築してください。",
  ],
  "Full-text": ["全文", "全文"],
  results: ["项结果", "件の結果"],
  "No matches": ["没有匹配项", "該当なし"],
  "Try different terms or include all languages.": [
    "请尝试其他关键词或包含所有语言。",
    "別の語句または全言語で検索してください。",
  ],
  "Source unavailable": ["来源不可用", "参照元なし"],
  "· Literal in title": ["· 标题包含原词", "· タイトルに一致"],
  "· Literal in text": ["· 正文包含原词", "· 本文に一致"],
  "Compare scores only within this search and method.": [
    "请仅在同一次搜索和同一方法内比较分数。",
    "スコアは同じ検索と方式の中で比較してください。",
  ],
  Score: ["分数", "スコア"],
  Previous: ["上一页", "前へ"],
  Next: ["下一页", "次へ"],
  "No readable corpus. Use Manage files to create a knowledge base or check access.": [
    "没有可读资料。请在文件管理中创建知识库或核对权限。",
    "閲覧できる資料がありません。ファイル管理で作成するか権限を確認してください。",
  ],
  "No readable corpus available. Check access and refresh.": [
    "没有可读资料，请检查权限并刷新。",
    "閲覧できる資料がありません。権限を確認して更新してください。",
  ],
  Corpora: ["语料库", "資料一覧"],
  "Local reader": ["本地读者", "ローカル閲覧者"],
  "Private session": ["私有会话", "プライベートセッション"],
  "Sign out": ["退出登录", "ログアウト"],
  Library: ["资料库", "ライブラリ"],
  "Refresh library": ["刷新资料库", "ライブラリを更新"],
  Refresh: ["刷新", "更新"],
  "Loading library…": ["正在加载资料库…", "ライブラリ読み込み中…"],
  "Access or version changed. Close and refresh the library.": [
    "访问权限或版本已变化，请关闭并刷新。",
    "権限または版が変わりました。閉じて更新してください。",
  ],
  "Check your operator key.": ["请检查操作员密钥。", "管理キーを確認してください。"],
  "The file list changed. Refresh files to start over.": [
    "文件列表已变化，请刷新文件并重新开始。",
    "一覧が変わりました。更新してやり直してください。",
  ],
  "Resource reserve reached. Resume from the local operator console.": [
    "已触发资源保护，请在本地操作台续接。",
    "リソース保護が作動しました。ローカル操作画面で再開してください。",
  ],
  "Check the library before retrying.": [
    "重试前请先核对资料库。",
    "再試行前にライブラリを確認してください。",
  ],
  "Local operator": ["本地操作员", "ローカル管理者"],
  "Close tools": ["关闭工具", "ツールを閉じる"],
  "Manage knowledge bases": ["管理知识库", "ナレッジベース管理"],
  Verifying: ["验证中", "検証中"],
  "Use your separate operator key to sign changes. Closing this panel locks the tools.": [
    "请使用独立的操作员密钥为变更签名。关闭此面板将锁定工具。",
    "専用の管理キーで変更に署名します。パネルを閉じると再びロックされます。",
  ],
  "Operator key": ["操作员密钥", "管理キー"],
  "Unlock tools": ["解锁工具", "ロック解除"],
  Destination: ["目标知识库", "対象"],
  "Create a knowledge base": ["新建知识库", "新しいナレッジベース"],
  Creating: ["创建中", "作成中"],
  "Knowledge base name": ["知识库名称", "ナレッジベース名"],
  "Create knowledge base": ["创建知识库", "ナレッジベースを作成"],
  "Knowledge base created.": ["已创建知识库。", "作成しました。"],
  "Manage files": ["管理文件", "ファイル管理"],
  "Back to results": ["返回结果", "結果に戻る"],
  "Close document": ["关闭文档", "文書を閉じる"],
  "Previous citation": ["上一条引用", "前の引用"],
  "Next citation": ["下一条引用", "次の引用"],
  Unavailable: ["不可用", "利用不可"],
  "Unknown language": ["语言未知", "言語不明"],
  source: ["来源", "出典"],
  "Download original": ["下载原件", "原本をダウンロード"],
  "Find literal text": ["查找原文", "文字列検索"],
  "Find literal text…": ["查找原文…", "文字列を検索…"],
  "Previous match": ["上一处匹配", "前の一致"],
  "Find next": ["查找下一处", "次を検索"],
  "No literal match in this document.": [
    "此文档中未找到原文匹配。",
    "文書に一致する文字列はありません。",
  ],
  "Previous PDF page": ["上一页 PDF", "前の PDF ページ"],
  "PDF page": ["PDF 页码", "PDF ページ"],
  "Next PDF page": ["下一页 PDF", "次の PDF ページ"],
  "No text on this page.": ["此页没有文字。", "このページにテキストはありません。"],
  "Saved index status unavailable.": ["已存索引状态不可用。", "保存索引の状態を取得できません。"],
  "Updating saved passages": ["正在更新已存段落", "保存箇所を更新中"],
  "Checking saved passages": ["正在核对已存段落", "保存箇所を確認中"],
  "Request rejected. Check the current version and limits before continuing.": [
    "请求被拒绝，请核实当前版本和限制后再继续。",
    "拒否されました。現行版と制限を確認してください。",
  ],
  "Index changed. Review progress before continuing.": [
    "索引已变化，请核实进度后再继续。",
    "索引が変わりました。進捗を確認してください。",
  ],
  "Outcome unknown. Refresh index before retrying.": [
    "结果未知，请刷新索引后再试。",
    "結果不明。索引を更新してから再試行してください。",
  ],
  "Saved passages": ["已存段落", "保存済み箇所"],
  "Refresh index": ["刷新索引", "索引を更新"],
  "Task center": ["任务中心", "タスク管理"],
  "Index task ·": ["索引任务 ·", "索引タスク ·"],
  "Browser control · signed batches of up to 8 files. Close to stop requesting work.": [
    "由浏览器控制，每批签名处理最多 8 份文件。关闭后不再请求新批次。",
    "ブラウザー制御で署名ごとに最大8件を処理します。閉じると新しい処理を要求しません。",
  ],
  "Operator handoff": ["操作员接管", "管理者に引き継ぐ"],
  "Pause after a batch. Open this library with operator access and refresh the index to resume the same build. Unattended delegation is off.":
    [
      "完成本批后暂停。操作员打开此知识库并刷新索引即可续建同一任务。无人值守委托已关闭。",
      "現在の処理後に一時停止します。管理者が同じ資料を開き索引を更新して再開します。無人委任は無効です。",
    ],
  "Cancel the outdated build before starting another.": [
    "请先取消过期任务，再开始构建。",
    "古い処理を中止してから開始してください。",
  ],
  "Create a candidate to index current versions.": [
    "创建候选索引以处理当前版本。",
    "現行版から候補を作成してください。",
  ],
  "Import files to start.": ["请先导入文件。", "まずファイルを取り込んでください。"],
  "Ready for review. Publication requires confirmation.": [
    "待审核。发布需要确认。",
    "確認待ちです。公開には承認が必要です。",
  ],
  "Wait for the current batch, then refresh.": [
    "请等待当前批次结束后刷新。",
    "処理後に更新してください。",
  ],
  "Resume from the committed prefix or build one batch.": [
    "从已提交的位置续建或只构建一批。",
    "保存位置から再開するか1回分を処理してください。",
  ],
  Epoch: ["代次", "世代"],
  Serving: ["正在使用", "提供中"],
  Unpublished: ["未发布", "未公開"],
  "files covered": ["份文件已覆盖", "件が対象"],
  "files in the published snapshot": ["份文件已发布", "件を公開済み"],
  "Index stale. Search includes only current, covered files.": [
    "索引已过期。仅搜索已覆盖的当前版本。",
    "索引が古いため対象内の現行版のみ検索します。",
  ],
  Build: ["构建", "構築"],
  "lease expired": ["租约已过期", "リース期限切れ"],
  "Committed files": ["已提交文件", "保存済みファイル"],
  "complete ·": ["已完成 ·", "完了 ·"],
  "remaining ·": ["剩余 ·", "残り ·"],
  "passages ·": ["段落 ·", "箇所 ·"],
  reused: ["已复用", "再利用"],
  "Paused by operator. The committed batch is safe.": [
    "操作员已暂停，已提交的批次安全保留。",
    "管理者が一時停止しました。保存分は維持されます。",
  ],
  "Batch failed. Review input limits before resuming.": [
    "批次失败，请核对输入限制后续建。",
    "処理失敗。入力制限を確認して再開してください。",
  ],
  "Worker interrupted. Resume from the verified checkpoint.": [
    "工作进程中断，请从已验证的检查点续建。",
    "処理中断。確認済みの位置から再開してください。",
  ],
  "Source changed. Cancel this build and create a fresh index.": [
    "来源已变化，请取消构建并重新创建索引。",
    "元データが変わりました。中止して索引を作成し直してください。",
  ],
  "Create saved index": ["创建持久索引", "保存索引を作成"],
  "Build one batch": ["构建一批", "1回分を構築"],
  "Resume build": ["续建索引", "構築を再開"],
  "Pausing…": ["正在暂停…", "一時停止中…"],
  "Pause after batch": ["本批后暂停", "今回の処理後に停止"],
  "Pause build": ["暂停构建", "構築を一時停止"],
  "Publish saved index": ["发布持久索引", "保存索引を公開"],
  "Cancel build": ["取消构建", "構築を中止"],
  "Roll back index": ["回滚索引", "索引を戻す"],
  "Stop this build and keep the current index?": [
    "停止构建并保留当前索引？",
    "構築を停止して現行索引を維持しますか。",
  ],
  "Switch the serving version? Only current files will be visible.": [
    "切换发布版本？仅显示当前文件。",
    "提供版を切り替えますか。現行ファイルのみ表示します。",
  ],
  Target: ["目标", "対象"],
  "· expected epoch": ["· 预期代次", "· 予定世代"],
  "Keep current state": ["保持现状", "現状維持"],
  Confirm: ["确认", "確定"],
  "Last operation ·": ["上次操作 ·", "最終操作 ·"],
  "Timed out waiting for a response. No automatic retry.": [
    "等待响应超时，不会自动重试。",
    "応答待ちがタイムアウトしました。自動再試行はしません。",
  ],
  "Model capability mismatch. Ask your operator to check the configured model.": [
    "模型能力不符，请操作员核实配置。",
    "モデル機能が一致しません。管理者に設定確認を依頼してください。",
  ],
  "Model access is off. Use TF-IDF and Extract quotes or configure a trusted offline model.": [
    "模型访问已关闭。请用 TF-IDF 摘录原文，或配置可信的离线模型。",
    "モデル利用は無効です。TF-IDF で引用するか信頼済みのオフラインモデルを設定してください。",
  ],
  "Local model service offline. Check the offline service and try again.": [
    "本地模型服务离线，请核实后重试。",
    "ローカルモデルはオフラインです。確認して再試行してください。",
  ],
  "Local model timed out. No automatic retry.": [
    "本地模型超时，不会自动重试。",
    "モデルがタイムアウトしました。自動再試行はしません。",
  ],
  "The selected model is missing. Check the installed tag with your operator.": [
    "缺少选定模型，请向操作员核实安装的版本。",
    "選択したモデルがありません。管理者に導入版を確認してください。",
  ],
  "Not enough memory for the model. Free memory or choose TF-IDF with Extract quotes.": [
    "模型内存不足，请释放内存或选择 TF-IDF 摘录原文。",
    "メモリ不足です。空きを増やすか TF-IDF で引用してください。",
  ],
  "The citation could not be verified. Use Extract quotes to inspect the source.": [
    "未能验证引用，请使用原文摘录核对。",
    "引用を検証できません。原文を抽出して確認してください。",
  ],
  "The library or model changed. Refresh before trying again.": [
    "资料库或模型已变化，请刷新后重试。",
    "資料またはモデルが変わりました。更新してください。",
  ],
  "The input or processing time exceeded the limit. Try a smaller library or a shorter question.": [
    "输入或处理时间超限，请缩小资料库或缩短问题。",
    "入力または時間の上限を超えました。対象を絞るか質問を短くしてください。",
  ],
  "The local model is unavailable or its answer could not be verified. Check the model and try again.":
    [
      "本地模型不可用或回答未通过验证，请检查模型。",
      "モデルが利用できないか回答を検証できません。モデルを確認してください。",
    ],
  "Access or index availability changed. Refresh your library.": [
    "权限或索引状态已变化，请刷新资料库。",
    "権限または索引が変わりました。更新してください。",
  ],
  "Stopped waiting. A local model call already in progress may still finish.": [
    "已停止等待，进行中的本地模型调用仍可能完成。",
    "待機を中止しました。処理中の呼び出しは完了する場合があります。",
  ],
  "Checking evidence and preparing an answer…": [
    "正在检查证据并准备回答…",
    "根拠を確認し回答を準備中…",
  ],
  "Finding relevant passages…": ["正在查找相关段落…", "関連箇所を検索中…"],
  "Saved index unavailable or changed. Refresh or explicitly choose Find passages.": [
    "持久索引不可用或已变化。请刷新或选择查找段落。",
    "保存索引が利用できないか変更されました。更新するか箇所検索を選んでください。",
  ],
  "Checking the current version…": ["正在核对当前版本…", "現行版を確認中…"],
  "Passage search and cited answers": ["段落检索与引文回答", "箇所検索と引用付き回答"],
  Availability: ["可用状态", "利用状況"],
  "BM25 ·": ["BM25 ·", "BM25 ·"],
  "TF-IDF · available": ["TF-IDF · 可用", "TF-IDF · 利用可"],
  "Embedding ·": ["嵌入模型 ·", "埋め込み ·"],
  "checked for this result": ["已为本次结果核实", "今回の結果で確認済み"],
  "Generator ·": ["生成模型 ·", "生成モデル ·"],
  "Question or search terms": ["问题或检索词", "質問または検索語"],
  "Ask a question or describe the passage you need…": [
    "输入问题或描述需要的段落…",
    "質問や必要な箇所を入力…",
  ],
  Vectors: ["向量", "ベクトル"],
  "Local TF-IDF": ["本地 TF-IDF", "ローカル TF-IDF"],
  "· not configured": ["· 未配置", "· 未設定"],
  "Include BM25": ["加入 BM25", "BM25 も使用"],
  "Find passages": ["查找段落", "箇所検索"],
  "Search saved index": ["搜索持久索引", "保存索引を検索"],
  "Extract quotes": ["摘录原文", "原文を抽出"],
  "Ask AI": ["提问 AI", "AI に質問"],
  "Import files to start searching.": ["请先导入文件。", "ファイルを取り込んでください。"],
  "TF-IDF matches shared terms without a model.": [
    "TF-IDF 通过共同词检索，无需模型。",
    "TF-IDF はモデルなしで共通語を検索します。",
  ],
  "Semantic search sends the query and current passages to your configured local model.": [
    "语义检索将查询和当前段落发送至配置的本地模型。",
    "意味検索は質問と対象箇所を設定済みのローカルモデルへ送ります。",
  ],
  "Search saved index uses only stored term counts, independently of these settings.": [
    "持久索引检索独立使用已存词频。",
    "保存索引は他の設定と独立して保存済みの語数を使います。",
  ],
  "Ask AI sends your question and up to four passages to the local generator.": [
    "提问 AI 将问题和最多四个段落发给本地生成模型。",
    "AI 質問では質問と最大4箇所をローカル生成モデルに送ります。",
  ],
  "Ask AI requires a configured local generator.": [
    "提问 AI 需要配置本地生成模型。",
    "AI 質問にはローカル生成モデルの設定が必要です。",
  ],
  "Cancel request": ["取消请求", "要求を中止"],
  "Saved index · hashed terms only · epoch": [
    "持久索引 · 仅哈希词频 · 代次",
    "保存索引 · ハッシュ語数のみ · 世代",
  ],
  "current files": ["份当前文件", "件の現行ファイル"],
  ". Index stale. Uncovered files are excluded. Rebuild or use Find passages.": [
    "。索引已过期，未覆盖的文件已排除。请重建或查找段落。",
    "。索引が古いため未反映分を除外しました。再構築または箇所検索を行ってください。",
  ],
  "Not enough supporting evidence.": ["证据不足。", "根拠が不足しています。"],
  "A complete condition or sentence could not be verified.": [
    "无法核实完整条件或语句。",
    "条件または文全体を確認できません。",
  ],
  "Selected statements disagree. Compare their dates and conditions.": [
    "选中语句存在冲突，请对比日期和条件。",
    "記述が矛盾しています。日付と条件を比較してください。",
  ],
  "Specify the exact subject and property.": [
    "请明确具体对象和属性。",
    "対象と属性を具体的に指定してください。",
  ],
  "Check the unit, condition or period of validity.": [
    "请核对单位、条件或有效期。",
    "単位・条件・有効期間を確認してください。",
  ],
  "Version changed. Refresh before trying again.": [
    "版本已变化，请刷新后重试。",
    "版が変わりました。更新してください。",
  ],
  "A requested attribute term was missing from the selected passages.": [
    "所选段落中缺少请求的属性词。",
    "選択した箇所に必要な属性語がありません。",
  ],
  "The proposed evidence did not establish all requested details.": [
    "当前证据未能支持全部请求细节。",
    "すべての詳細を裏付ける根拠がありません。",
  ],
  "Try a more specific question.": ["请尝试更具体的问题。", "質問を具体化してください。"],
  "Review the visible passages below or narrow the question.": [
    "请核对下方可见段落或缩小问题范围。",
    "下の閲覧可能な箇所を確認するか質問を絞ってください。",
  ],
  "Quotes from your files": ["文件原文摘录", "ファイルからの引用"],
  "Generated answer": ["生成回答", "生成した回答"],
  "Open citation": ["打开引用", "引用を開く"],
  "· Version": ["· 版本", "· 版"],
  "Generated text can be inaccurate. Check the highlighted source for each claim.": [
    "生成内容可能不准确，请逐条核对高亮原文。",
    "生成内容は不正確な場合があります。強調表示された原文を確認してください。",
  ],
  "Retrieved passages": ["检索到的段落", "検索した箇所"],
  "passages searched": ["个段落已检索", "箇所を検索"],
  "No matching passage. Try different terms.": [
    "没有匹配段落，请尝试其他词。",
    "該当箇所なし。他の語を試してください。",
  ],
  Fusion: ["融合", "融合"],
  Cosine: ["余弦", "コサイン"],
  "Interface language": ["界面语言", "表示言語"],
  ready: ["就绪", "準備完了"],
  unbuilt: ["未构建", "未構築"],
  stale: ["已过期", "期限切れ"],
  partial: ["部分覆盖", "一部のみ"],
  queued: ["排队中", "待機中"],
  paused: ["已暂停", "一時停止"],
  working: ["处理中", "処理中"],
  building: ["构建中", "構築中"],
  publish: ["发布", "公開"],
  rollback: ["回滚", "切り戻し"],
  cancel: ["取消", "中止"],
  create: ["创建", "作成"],
  claim: ["领取", "取得"],
  checkpoint: ["检查点", "保存位置"],
  pause: ["暂停", "一時停止"],
  off: ["已关闭", "無効"],
  "configured, unverified": ["已配置，尚未验证", "設定済み・未確認"],
  none: ["无", "なし"],
  " · unavailable": [" · 不可用", " · 利用不可"],
  higher: ["位上升", "位上昇"],
  lower: ["位下降", "位下降"],
  ranking: ["排名", "順位"],
  file: ["个文件", "件"],
  files: ["个文件", "件"],
  "searchable · epoch": ["可搜索 · 代次", "検索可 · 世代"],
  " · Subfolder": [" · 子文件夹", " · サブフォルダー"],
  page: ["页", "ページ"],
  pages: ["页", "ページ"],
  paragraphs: ["段落", "段落"],
  sheets: ["工作表", "シート"],
  rows: ["行", "行"],
  position: ["位置", "位置"],
  positions: ["位置", "位置"],
  "Remove {name}": ["移除 {name}", "解除 {name}"],
  "History {name}": ["历史 {name}", "履歴 {name}"],
  "Retry {name}": ["重试 {name}", "再試行 {name}"],
} as const
type Key = keyof typeof messages
const languages = ["en", "zh-CN", "ja"] as const
type Language = (typeof languages)[number]
const preference = "eks.interface.language"
const listeners = new Set<() => void>()
function initial(): Language {
  if (typeof window === "undefined") return "en"
  try {
    const tag = localStorage.getItem(preference)
    if (languages.includes(tag as Language)) return tag as Language
  } catch {
    /* A session can operate without persistence. */
  }
  return "en"
}
let current = initial()
export function language() {
  return current
}
export function tr(key: Key, values: Record<string, string | number> = {}) {
  const text = current === "en" ? key : messages[key][current === "ja" ? 1 : 0]
  return text.replace(/\{(\w+)\}/g, (_, k) => String(values[k] ?? ""))
}
export function statusText(value: string) {
  if (Object.hasOwn(messages, value)) return tr(value as Key)
  for (const [key, forms] of Object.entries(messages))
    if (forms.some((form) => form === value)) return tr(key as Key)
  return value
}
function subscribe(notify: () => void) {
  listeners.add(notify)
  return () => {
    listeners.delete(notify)
  }
}
export function useLanguage() {
  return useSyncExternalStore(subscribe, language)
}
export function LanguageMenu() {
  const code = useLanguage()
  return (
    <select
      className="language-menu"
      aria-label={tr("Interface language")}
      value={code}
      onChange={(e) => {
        const next = languages.find((k) => k === e.target.value)
        if (!next) return
        current = next
        document.documentElement.lang = next
        try {
          if (next === "en") localStorage.removeItem(preference)
          else localStorage.setItem(preference, next)
        } catch {
          /* session only */
        }
        listeners.forEach((fn) => fn())
      }}
    >
      <option value="en">English</option>
      <option value="zh-CN">简体中文</option>
      <option value="ja">日本語</option>
    </select>
  )
}

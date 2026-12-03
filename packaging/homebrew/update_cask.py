"""Write Casks/kubeock.rb for a release (used by the release workflow).

    python3 packaging/homebrew/update_cask.py 0.4.0 <folder with the two .pkg files>
"""
import hashlib, os, sys

ver, folder = sys.argv[1], sys.argv[2]
sha = {}
for arch in ("arm64", "x86_64"):
    p = os.path.join(folder, f"kubeock-{ver}-macos-{arch}.pkg")
    sha[arch] = hashlib.sha256(open(p, "rb").read()).hexdigest()

cask = f'''cask "kubeock" do
  arch arm: "arm64", intel: "x86_64"

  version "{ver}"
  sha256 arm:   "{sha["arm64"]}",
         intel: "{sha["x86_64"]}"

  url "https://github.com/vishal-9878/Kubeock/releases/download/v#{{version}}/kubeock-#{{version}}-macos-#{{arch}}.pkg"
  name "Kubeock"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/Kubeock"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "kubeock-#{{version}}-macos-#{{arch}}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.kubeock"],
            delete:  [
              "/Applications/kubeock.app",
              "/usr/local/bin/kubeock",
              "/usr/local/bin/kubeock-ui",
              "/usr/local/lib/kubeock",
            ]

  zap trash: [
    "~/.cache/kubeock",
    "~/.config/kubeock",
  ]
end
'''
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Casks", "kubeock.rb")
open(out, "w").write(cask)
print(f"wrote Casks/kubeock.rb for {ver}")
